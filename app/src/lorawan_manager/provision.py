"""Confirm a new registration, write its credentials over USB and verify a decoded sample."""

import json
import re
import secrets
import sys

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton


class ProvisionDialog(QDialog):
    def __init__(self, bench, plan, settings, save):
        super().__init__(bench)
        self.setWindowTitle("Provision device · MCP9808")
        self.setMinimumWidth(530)
        self.bench, self.plan, self.save = bench, plan, save
        self.settings = settings
        self.scope = settings.credential_scope()
        self.connection = dict(address=settings.address.text().strip(), tenant=self.scope.split("|")[2],
                               token=settings.token.text().strip(), tls=settings.tls.isChecked())
        self.phase = "identify"
        self.eui = self.key = ""
        self.request = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timeout)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(bench.project))
        self.process.started.connect(self.send)
        self.process.finished.connect(self.finished_request)
        self.process.errorOccurred.connect(self.process_error)
        form = QFormLayout(self)
        form.addRow("Server / tenant", QLabel(self.scope))
        self.identity = QLabel("Reading USB…")
        self.identity.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("DevEUI", self.identity)
        self.application = QComboBox()
        self.profile = QComboBox()
        self.new_app = QLineEdit()
        self.new_app.setPlaceholderText("Name of the new application")
        self.application.addItem("Select application…", "")
        self.application.addItem("Create new application…", "+")
        self.auto_profile = QCheckBox("Find or create dedicated MCP9808 profile")
        self.auto_profile.setChecked(True)
        self.auto_profile.setToolTip(
            "Ignore the saved profile and look for the dedicated profile for this interval. "
            "Creation requires confirmation. Uncheck to select an existing profile manually."
        )
        self.profile.addItem("Select existing profile…", "")
        for box, source, field in [(self.application, settings.application, "application"),
                                   (self.profile, settings.profile, "profile")]:
            for i in range(source.count()):
                if source.itemData(i):
                    box.addItem(source.itemText(i), source.itemData(i))
            if plan.get("scope") == self.scope:
                box.setCurrentIndex(max(0, box.findData(plan.get(field))))
        self.application.currentIndexChanged.connect(self.app_changed)
        form.addRow("Application", self.application)
        form.addRow("New application", self.new_app)
        self.app_changed()
        form.addRow("Device profile", self.auto_profile)
        form.addRow("Existing profile", self.profile)
        form.setRowVisible(self.profile, False)
        self.auto_profile.toggled.connect(lambda checked: form.setRowVisible(self.profile, not checked))
        self.profile.setToolTip("Verify EU868, Class A, OTAA, 1.0.4, RP002-1.0.4, interval, codec and measurements.")
        self.join = QLineEdit("02" + secrets.token_hex(7))
        self.join.setToolTip("Local test JoinEUI. Replace with your assigned 16 hexadecimal digits if available.")
        form.addRow("JoinEUI", self.join)
        self.live = QLabel()
        self.live.setTextFormat(Qt.TextFormat.PlainText)
        self.live.setWordWrap(True)
        form.addRow(self.live)
        self.refresh_live()
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        form.addRow(self.status)
        self.action = QPushButton("Check device and profile")
        self.action.clicked.connect(self.advance)
        form.addRow(self.action)
        self.controls = (self.application, self.auto_profile, self.profile, self.join)
        self.identify()

    def refresh_live(self):
        self.live.setText("   ".join(label.text() for label in self.bench.indicators.values()))

    def app_changed(self):
        self.new_app.setEnabled(self.application.isEnabled() and self.application.currentData() == "+")

    def identify(self):
        self.phase = "retry" if self.key else "identify"
        self.action.setEnabled(False)
        self.status.setText("Waiting for USB firmware. Press EN if the board has just started.")
        self.timer.start(9000)
        self.write(b"INFO1\n")

    def write(self, data):
        try:
            if data == b"INFO1\n" and not self.bench.serial:
                self.bench.toggle_monitor()
            if self.bench.serial and self.bench.serial.write(data) == len(data):
                return
        except OSError:
            pass
        self.timeout()

    def receive(self, line):
        self.refresh_live()
        info = re.fullmatch(r"\[USB1\] ([0-9A-Fa-f]{16}) (READY|LOCKED) (\d+)", line)
        if info and self.phase in ("identify", "retry"):
            self.timer.stop()
            eui, state, seconds = info.groups()
            if self.plan.get("ota_eui") and self.plan["ota_eui"] != eui.lower():
                self.status.setText("Board does not match the OTA binding. Clone the plan for a new board.")
                return
            if self.key and self.eui != eui.lower():
                self.timeout()
                self.status.setText("Different board. USB write blocked. Reconnect the original board.")
                return
            self.eui = eui.lower()
            self.identity.setText(self.eui)
            if self.key and state == "LOCKED":
                self.phase = "poll"
                self.action.setText("Check measurement again")
                self.status.setText("Board locked after USB retry. Checking reception without rewriting keys…")
                self.timer.start(5000)
                return
            if state != "READY" or int(seconds) != self.plan["seconds"]:
                self.status.setText("Board locked or interval mismatch. Check the log. No credentials overwritten.")
                return
            if self.key:
                self.write_key()
                return
            self.phase = "select"
            self.action.setText("Check device and profile")
            self.action.setEnabled(True)
            self.status.setText("Choose an application. The first check is read-only.")
        elif self.phase == "write" and line == "[USB1] SAVED":
            self.key = ""
            self.plan["provisioned"] = True
            self.save()
            self.phase = "poll"
            self.status.setText("NVS verified. Restarting and waiting for a decoded temperature…")
            self.timer.start(5000)
        elif self.phase == "write" and line == "[USB1] REJECTED":
            self.timeout()

    def advance(self):
        if self.phase in ("identify", "retry", "write"):
            self.identify()
            return
        if self.phase == "poll":
            self.poll()
            return
        app = self.application.currentData()
        join = self.join.text().strip().lower()
        if not app or (app == "+" and not self.new_app.text().strip()):
            self.status.setText("Select an application or enter its new name.")
            return
        if not re.fullmatch("[0-9a-f]{16}", join) or not int(join, 16):
            self.status.setText("Enter a nonzero 16-digit hexadecimal JoinEUI.")
            return
        profile = "" if self.auto_profile.isChecked() else self.profile.currentData()
        if not self.auto_profile.isChecked() and not profile:
            self.status.setText("Select an existing profile or enable automatic MCP9808 profile selection.")
            return
        self.options = dict(application="" if app == "+" else app, new_app=self.new_app.text().strip(),
                            profile=profile, name=self.plan["name"],
                            seconds=self.plan["seconds"], join=join)
        self.call("bench_check", **self.options)

    def call(self, operation, **options):
        for widget in self.controls:
            widget.setEnabled(False)
        self.app_changed()
        self.action.setEnabled(False)
        self.operation = operation
        self.request = dict(self.connection, operation=operation, eui=self.eui, **options)
        self.status.setText("Contacting ChirpStack…")
        self.process.start(sys.executable, ["-m", "lorawan_manager.chirpstack"])

    def send(self):
        self.process.write(json.dumps(self.request).encode())
        self.request = None
        self.process.closeWriteChannel()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.failure("Could not start ChirpStack client.")

    def failure(self, message):
        if self.phase == "select":
            for widget in self.controls:
                widget.setEnabled(True)
            self.app_changed()
        if self.operation == "bench_create":
            message += " Check the inventory before retrying. Partial changes may remain."
        self.status.setText(message)
        self.action.setEnabled(True)

    def finished_request(self, code, status):
        raw = bytes(self.process.readAllStandardOutput())
        try:
            result = json.loads(raw)
        except ValueError:
            self.failure("Invalid ChirpStack response.")
            return
        if "error" in result or "message" in result:
            self.failure(result.get("message") or "ChirpStack: " + result["error"])
        elif self.operation == "bench_check":
            self.confirm(result)
        elif self.operation == "bench_create":
            self.key = result.pop("key")
            self.marker = result["bench_id"]
            self.plan.update(scope=self.scope, application=result["application"], profile=result["profile"],
                             dev_eui=self.eui, provisioned=False)
            self.write_key()
            for box, field, label in ((self.settings.application, "application", "app_name"),
                                      (self.settings.profile, "profile", "profile_name")):
                if box.findData(result[field]) < 0:
                    box.addItem(self.preview[label], result[field])
            self.save()
        elif "temperature" in result:
            self.key = ""
            self.phase = "done"
            if not self.plan.get("provisioned"):
                self.plan["provisioned"] = True
                self.save()
            self.bench.indicate("ChirpStack", True, f"{result['temperature']:g} °C")
            self.refresh_live()
            self.status.setText(f"ChirpStack decoded {result['temperature']} °C. Close to view the serial log.")
            self.action.setText("Measurement verified")
        elif self.remaining:
            self.status.setText("Waiting for the first decoded uplink…")
            self.timer.start(5000)
        else:
            self.status.setText("No decoded sample yet. Check join, gateway and codec. You can check again.")
            self.action.setEnabled(True)

    def confirm(self, preview):
        msg = QMessageBox(self)
        msg.setWindowTitle("Confirm registration")
        msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setText(f"Register {self.plan['name']} ({self.eui}) on {self.scope}?\n"
                    f"{'Use' if preview['application'] else 'Create'} application {preview['app_name']}\n"
                    f"{'Use' if preview['profile'] else 'Create'} profile {preview['profile_name']}\n"
                    f"EU868 · Class A · OTAA 1.0.4 · RP002-1.0.4 · {self.plan['seconds']} s\n"
                    f"JoinEUI {self.options['join']} · Generate a private AppKey, write USB NVS and reboot."
                    + ("" if self.connection["tls"] else
                       "\nWARNING: No TLS. API token and AppKey travel unencrypted. Use only a trusted network."))
        msg.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        msg.setDefaultButton(QMessageBox.StandardButton.No)
        if msg.exec() == QMessageBox.StandardButton.Yes and self.bench.serial:
            self.preview = preview
            self.call("bench_create", preview=preview, **self.options)
        else:
            self.failure("Cancelled. No changes made.")

    def write_key(self):
        self.phase = "write"
        self.remaining = 36
        self.action.setText("Check measurement again")
        self.action.setEnabled(False)
        self.status.setText("Registered. Waiting for USB storage confirmation…")
        self.timer.start(8000)
        self.write(f"SET1 {self.eui} {self.options['join']} {self.key}\n".encode())

    def poll(self):
        if not self.remaining:
            self.remaining = 36
        self.remaining -= 1
        self.call("bench_sample", bench_id=self.marker)

    def timeout(self):
        if self.phase == "poll":
            self.poll()
            return
        self.timer.stop()
        self.action.setEnabled(True)
        self.action.setText("Retry USB" if self.key else "Read board again")
        self.status.setText("Registered, USB unconfirmed. Keep this window open and retry with the same board."
                            if self.key else "No USB reply. Upload the new firmware, start monitoring and press EN.")

    def reject(self):
        if self.process.state() != QProcess.ProcessState.NotRunning or self.phase == "write" and self.timer.isActive():
            return
        if self.key and QMessageBox.question(self, "USB not confirmed",
                "Discard the in-memory USB retry? The registration will remain in ChirpStack.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.timer.stop()
        self.key = ""
        super().reject()
