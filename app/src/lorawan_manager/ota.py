"""MCP9808 Wi-Fi maintenance dialog. USB setup is separate from OTAA registration."""

import json
import re
import sys

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import (QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox)


def config_packet(eui, ssid, wifi, password):
    if not re.fullmatch("[0-9a-f]{16}", eui):
        raise ValueError("Check the USB board first.")
    fields = []
    for name, value, low, high in (("SSID", ssid, 1, 32), ("Wi-Fi password", wifi, 8, 63),
                                   ("OTA password", password, 8, 63)):
        raw = value.encode("utf-8")
        if not low <= len(raw) <= high or b"\x00" in raw:
            raise ValueError(f"{name} must be {low}–{high} UTF-8 bytes. Check ChirpStack connections.")
        fields.append(raw.hex())
    return f"CFG1 {eui} {' '.join(fields)}\n".encode()


class OtaDialog(QDialog):
    def __init__(self, bench):
        super().__init__(bench)
        self.bench = bench
        self.plan = bench.plan
        self.settings = bench.settings
        self.eui = self.plan.get("ota_eui", "")
        self.pending = ""
        self.request = None
        self.setWindowTitle("Wi-Fi OTA · MCP9808")
        self.resize(620, 480)
        form = QFormLayout(self)
        note = QLabel("First install the OTA-capable firmware by USB. Start the serial monitor, "
                      "then store the Wi-Fi and OTA credentials on this board once. "
                      "Use only a trusted 2.4 GHz network. Measurements pause during OTA.")
        note.setWordWrap(True)
        form.addRow(note)
        self.identity = QLabel(self.eui or "Not configured")
        form.addRow("Bound DevEUI", self.identity)
        self.configure = QPushButton("Configure Wi-Fi and OTA via USB…")
        self.configure.setToolTip("Read the USB board ID before confirming. OTAA credentials are left intact.")
        self.configure.clicked.connect(self.identify)
        form.addRow(self.configure)
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 15)
        self.minutes.setValue(5)
        self.minutes.setSuffix(" min")
        form.addRow("OTA window", self.minutes)
        self.local = QPushButton("Start OTA via USB")
        self.local.clicked.connect(self.start_usb)
        self.remote = QPushButton("Queue OTA via ChirpStack…")
        self.remote.setToolTip("Class A receives this command after an uplink. No passwords travel over LoRaWAN.")
        self.remote.clicked.connect(self.queue)
        form.addRow(self.local, self.remote)
        self.host = QLineEdit()
        self.host.setPlaceholderText("ESP32 IPv4 address or mDNS name")
        self.host.setToolTip("If .local discovery fails, enter the device IP from the USB log or your router.")
        form.addRow("OTA host", self.host)
        self.upload = QPushButton("Build and upload over Wi-Fi…")
        self.upload.clicked.connect(self.start_upload)
        form.addRow(self.upload)
        self.status = QLabel("Open an OTA window before uploading.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        form.addRow(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(500)
        form.addRow(self.log)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.timed_out)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(bench.project))
        self.process.setProcessEnvironment(bench.process.processEnvironment())
        self.process.started.connect(self.send)
        self.process.readyReadStandardError.connect(self.read_errors)
        self.process.readyReadStandardOutput.connect(self.output)
        self.process.finished.connect(self.finished_job)
        self.process.errorOccurred.connect(self.process_error)
        self.update_identity()

    def update_identity(self):
        if self.eui:
            self.identity.setText(self.eui)
            self.host.setText(f"mcp-{self.eui}.local")
        self.busy("")

    def busy(self, state):
        self.pending = state
        self.configure.setEnabled(not state)
        for widget in (self.local, self.remote, self.upload, self.minutes, self.host):
            widget.setEnabled(bool(self.eui) and not state)

    def confirm(self, message):
        box = QMessageBox(self)
        box.setWindowTitle("Confirm Wi-Fi OTA")
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText(message)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def usb(self, state, packet):
        if not self.bench.serial:
            self.status.setText("Close this dialog, open the USB serial monitor and press EN first.")
            return
        try:
            if self.bench.serial.write(packet) != len(packet):
                raise OSError
        except OSError:
            self.status.setText("USB write failed. Check the serial monitor.")
            return
        self.busy(state)
        self.timer.start(40000 if state == "start" else 12000)
        self.status.setText("Waiting for ESP32…")

    def identify(self):
        self.usb("identify", b"OTAINFO1\n")

    def start_usb(self):
        self.usb("start", f"RUN1 {self.eui} {self.minutes.value():02d}\n".encode())

    def timed_out(self):
        self.busy("")
        self.status.setText("No USB confirmation. Check the monitor and install the new firmware via USB first.")

    def receive(self, line):
        if not line.startswith("[OTA1] "):
            return
        self.log.appendPlainText(line)
        board = re.fullmatch(r"\[OTA1\] BOARD ([a-f0-9]{16}) (SET|EMPTY)", line)
        if board and self.pending == "identify":
            self.timer.stop()
            self.busy("")
            target = board[1]
            if any(self.plan.get(key) and self.plan[key] != target for key in ("dev_eui", "ota_eui")):
                self.status.setText("DevEUI mismatch. No settings sent.")
                return
            ssid = self.settings.ssid.text()
            try:
                packet = config_packet(target, ssid, self.settings.wifi_password.text(),
                                       self.settings.ota_password.text())
            except ValueError as error:
                self.status.setText(str(error))
                return
            if self.confirm(f"Bind {self.plan['name']} to {target} for OTA and write credentials for "
                            f"{ssid} over USB? Existing Wi-Fi and OTA settings will be replaced."):
                self.target = target
                self.usb("save", packet)
            else:
                self.status.setText("Cancelled. No credentials sent.")
        elif self.pending == "save" and line == f"[OTA1] SAVED {self.target}":
            self.timer.stop()
            self.eui = self.plan["ota_eui"] = self.target
            self.bench.save()
            self.update_identity()
            self.status.setText("Credentials saved. Start OTA via USB or queue a downlink.")
        elif self.pending in ("start", "save", "identify") and line != "[OTA1] Connecting":
            self.timer.stop()
            self.busy("")
            self.status.setText(line)
        if line.startswith("[OTA1] READY "):
            self.host.setText(line.split()[2])
            self.status.setText("Wi-Fi ready. Start the upload now.")
        elif line == "[OTA1] Closed":
            self.status.setText("Window closed. Open another window before uploading.")

    def queue(self):
        s = self.settings
        if not (s.connected and self.plan.get("scope") == s.credential_scope()
                and self.plan.get("application") and self.plan.get("profile")):
            self.status.setText("Test the connection to the plan's ChirpStack tenant first.")
            return
        minutes = self.minutes.value()
        if self.confirm(f"Queue {minutes} min of Wi-Fi OTA for {self.eui} after its next uplink? "
                        f"fPort 1 · 02 {minutes:02X}"):
            self.launch("queue", "chirpstack", dict(
                address=s.address.text().strip(), tenant=s.credential_scope().split("|")[2],
                token=s.token.text().strip(), tls=s.tls.isChecked(), operation="bench_ota",
                application=self.plan["application"], profile=self.plan["profile"],
                seconds=self.plan["seconds"], eui=self.eui, minutes=minutes))

    def start_upload(self):
        host = self.host.text().strip()
        password = self.settings.ota_password.text()
        if not host or not password:
            self.status.setText("Check the OTA host and OTA password.")
            return
        if self.confirm(f"Build {self.plan['name']} and replace firmware on {self.eui} at {host}? "
                        "Keep power connected. Use a trusted network."):
            self.launch("upload", "ota_upload", dict(host=host, eui=self.eui, password=password))

    def launch(self, state, module, request):
        self.busy(state)
        self.request = request
        self.status.setText("Contacting ChirpStack…" if state == "queue" else "Building and uploading…")
        self.process.start(sys.executable, ["-m", "lorawan_manager." + module])

    def send(self):
        self.process.write(json.dumps(self.request).encode())
        self.request = None
        self.process.closeWriteChannel()

    def output(self):
        if self.pending == "upload":
            self.log.appendPlainText(bytes(self.process.readAllStandardOutput()).decode(errors="replace").rstrip())

    def read_errors(self):
        self.log.appendPlainText(bytes(self.process.readAllStandardError()).decode(errors="replace").rstrip())

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.request = None
            self.busy("")
            self.status.setText("Could not start worker.")

    def finished_job(self, code, status):
        self.output()
        if self.pending == "upload" and code == 3 and status == QProcess.ExitStatus.NormalExit:
            self.status.setText("Transferred, boot unconfirmed. Check USB or ChirpStack before retrying.")
        elif code or status != QProcess.ExitStatus.NormalExit:
            self.status.setText("Operation failed. Check the log and device status before retrying.")
        elif self.pending == "queue":
            try:
                result = json.loads(bytes(self.process.readAllStandardOutput()))
            except ValueError:
                result = {}
            self.status.setText("Queued. Wait for the next uplink and Wi-Fi connection before uploading."
                                if result.get("queue_id") else result.get("message") or result.get("error")
                                or "Queue status unknown. Check ChirpStack.")
        else:
            self.status.setText("Firmware boot verified. Check new uplinks in ChirpStack.")
        self.busy("")

    def reject(self):
        if self.pending not in ("queue", "upload", "save"):
            self.timer.stop()
            super().reject()
