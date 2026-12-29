"""MCP9808 Wi-Fi maintenance dialog. USB setup is separate from OTAA registration."""

import json
import re
import sys

from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QMessageBox,
                               QPlainTextEdit, QPushButton, QSpinBox)


from .passwords import password_field
from .ssid import checked_ssid, ssid_hint


def config_packet(eui, ssid, wifi, password):
    if not re.fullmatch("[0-9a-f]{16}", eui):
        raise ValueError("Check the USB board first.")
    ssid = checked_ssid(ssid)
    fields = []
    for name, value, low, high in (("SSID", ssid, 1, 32), ("Wi-Fi password", wifi, 8, 63),
                                   ("OTA password", password, 8, 63)):
        raw = value.encode("utf-8")
        if not low <= len(raw) <= high or b"\x00" in raw:
            raise ValueError(f"{name} must be {low}–{high} UTF-8 bytes. Check ChirpStack connections.")
        fields.append(raw.hex())
    return f"CFG1 {eui} {' '.join(fields)}\n".encode()


def wifi_failure(line):
    if line == "[WiFi] DHCP_TIMEOUT":
        return ("Connected to the access point but no IPv4 address arrived. "
                "Check the router's DHCP leases and pool for the STA MAC in the log.")
    if line == "[WiFi] STA_INIT_FAILED":
        return "ESP32 could not start Wi-Fi station mode. Check power and the USB log."
    match = re.fullmatch(r"\[WiFi\] LINK_FAILED (\d+)", line)
    if not match:
        return ""
    reason = int(match[1])
    if reason == 201:
        return "No suitable access point found. Check the exact SSID, 2.4 GHz coverage and security mode."
    if reason in (2, 15, 202, 204):
        return (f"Wi-Fi authentication or handshake failed ({reason}). "
                "Check the Wi-Fi password, AP security mode and signal strength.")
    if reason in (4, 5, 203):
        return f"Association failed ({reason}). Check access point logs, client limits and MAC filtering."
    if reason == 200:
        return "Beacon timeout. Check signal strength and access point availability."
    return "No Wi-Fi link at timeout. Check the scan and disconnect messages in the log."


class CredentialReview(QDialog):
    def __init__(self, parent, target):
        super().__init__(parent)
        self.target = target
        self.setWindowTitle("Review Wi-Fi and OTA settings")
        self.resize(580, 300)
        form = QFormLayout(self)
        device = QLabel()
        device.setTextFormat(Qt.TextFormat.PlainText)
        device.setText(f"{parent.plan['name']} · {target}")
        form.addRow("USB device", device)
        self.ssid = QLineEdit(parent.settings.ssid.text())
        form.addRow("Wi-Fi SSID", self.ssid)
        self.ssid_hint = ssid_hint(form, self.ssid)
        self.wifi = password_field(form, "Wi-Fi password", "Password for the 2.4 GHz network.")
        self.ota = password_field(form, "OTA password", "Separate password used when uploading firmware.")
        self.wifi.setText(parent.settings.wifi_password.text())
        self.ota.setText(parent.settings.ota_password.text())
        note = QLabel("These are the values to send from this computer. Writing replaces the board's "
                      "Wi-Fi and OTA settings. Corrections apply to this session. Save separately in "
                      "ChirpStack connections to update the system credential store.")
        note.setWordWrap(True)
        form.addRow(note)
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        form.addRow(self.warning)
        for field in (self.ssid, self.wifi, self.ota):
            field.textChanged.connect(self.check_spaces)
        self.check_spaces()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        write = buttons.button(QDialogButtonBox.StandardButton.Save)
        write.setText("Write to ESP32 via USB")
        write.setAutoDefault(False)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setDefault(True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def check_spaces(self):
        names = [name for name, field in (("Wi-Fi password", self.wifi),
                                          ("OTA password", self.ota)) if field.text() != field.text().strip()]
        self.warning.setText("Leading or trailing spaces will be preserved in " + ", ".join(names) if names else "")

    def accept(self):
        try:
            self.ssid.setText(checked_ssid(self.ssid.text()))
            self.packet = config_packet(self.target, self.ssid.text(), self.wifi.text(), self.ota.text())
        except ValueError as error:
            self.warning.setText(str(error))
            return
        super().accept()


class OtaDialog(QDialog):
    def __init__(self, bench):
        super().__init__(bench)
        self.bench = bench
        self.plan = bench.plan
        self.settings = bench.settings
        self.eui = self.plan.get("ota_eui", "")
        self.failure_hint = ""
        self.connection_failed = False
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
        self.debug = QCheckBox("Wi-Fi debug for USB start (lists nearby networks)")
        self.debug.setToolTip("Print SSIDs and their bytes to the serial log. Requires updated firmware.")
        form.addRow(self.debug)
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
        self.probe = QPushButton("Check OTA host")
        self.probe.setToolTip("Check that the selected DevEUI answers over Wi-Fi. No upload or USB required.")
        self.probe.clicked.connect(self.check_host)
        self.upload = QPushButton("Build and upload over Wi-Fi…")
        self.upload.clicked.connect(self.start_upload)
        form.addRow(self.probe, self.upload)
        self.verified = QLabel("✓ OTA complete. Device and running firmware verified.")
        self.verified.setStyleSheet("background: #d7f5df; color: #14532d; padding: 6px; font-weight: bold;")
        self.verified.hide()
        form.addRow(self.verified)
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
        if state:
            self.verified.hide()
        self.pending = state
        self.configure.setEnabled(not state)
        for widget in (self.debug, self.local, self.remote, self.probe, self.upload, self.minutes, self.host):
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
        self.timer.start(55000 if state == "start" else 12000)
        self.status.setText("Waiting for ESP32…")

    def identify(self):
        self.usb("identify", b"OTAINFO1\n")

    def start_usb(self):
        suffix = " DEBUG" if self.debug.isChecked() else ""
        self.usb("start", f"RUN1 {self.eui} {self.minutes.value():02d}{suffix}\n".encode())

    def timed_out(self):
        self.busy("")
        self.status.setText("No USB confirmation. Check the monitor and install the new firmware via USB first.")

    def receive(self, line):
        if not line.startswith(("[OTA1] ", "[WiFi] ")):
            return
        self.log.appendPlainText(line)
        if line.startswith("[WiFi] "):
            self.failure_hint = wifi_failure(line)
            self.status.setText(self.failure_hint or line[7:])
            return
        if line == "[OTA1] Connecting":
            if self.pending != "upload":
                self.verified.hide()
            self.failure_hint = ""
            self.connection_failed = False
        elif line == "[OTA1] Wi-Fi connection failed":
            self.connection_failed = True
        board = re.fullmatch(r"\[OTA1\] BOARD ([a-f0-9]{16}) (SET|EMPTY)", line)
        if board and self.pending == "identify":
            self.timer.stop()
            self.busy("")
            target = board[1]
            if any(self.plan.get(key) and self.plan[key] != target for key in ("dev_eui", "ota_eui")):
                self.status.setText("DevEUI mismatch. No settings sent.")
                return
            review = CredentialReview(self, target)
            if review.exec():
                self.target = target
                self.settings.ssid.setText(review.ssid.text())
                self.settings.wifi_password.setText(review.wifi.text())
                self.settings.ota_password.setText(review.ota.text())
                self.usb("save", review.packet)
            else:
                self.status.setText("Cancelled. No credentials sent.")
            review.deleteLater()
        elif self.pending == "save" and line == f"[OTA1] SAVED {self.target}":
            self.timer.stop()
            self.eui = self.plan["ota_eui"] = self.target
            self.bench.save()
            self.update_identity()
            self.status.setText("ESP32 verified the saved values. Start OTA via USB to test Wi-Fi. The upload tests the OTA password.")
        elif self.pending == "start" and line == "[OTA1] REJECTED" and self.debug.isChecked():
            self.timer.stop()
            self.busy("")
            self.status.setText("Debug request rejected. Check DevEUI or disable debug and update firmware first.")
        elif self.pending in ("start", "save", "identify") and line != "[OTA1] Connecting":
            self.timer.stop()
            self.busy("")
            self.status.setText(line)
        if line.startswith("[OTA1] READY "):
            self.host.setText(line.split()[2])
            self.status.setText("Wi-Fi ready. Start the upload now.")
        elif line == "[OTA1] Closed":
            if not self.verified.isHidden():
                return
            if self.connection_failed and self.failure_hint:
                self.status.setText(self.failure_hint)
            elif self.connection_failed:
                self.status.setText("Wi-Fi failed before obtaining an IP address. Review SSID and Wi-Fi password "
                                    "under Configure Wi-Fi and OTA via USB. Check 2.4 GHz and DHCP.")
            else:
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

    def check_host(self):
        host = self.host.text().strip()
        if not host:
            self.status.setText("Enter the ESP32 IP address or mDNS name.")
            return
        self.launch("probe", "ota_upload", dict(host=host, eui=self.eui, check_only=True))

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
        self.status.setText({"queue": "Contacting ChirpStack…", "probe": "Checking the OTA host…",
                             "upload": "Building and uploading…"}[state])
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
            self.status.setText("Transfer complete. Boot unconfirmed. See the log and check new uplinks before retrying.")
        elif self.pending == "probe":
            address = bytes(self.process.readAllStandardOutput()).decode(errors="replace").strip()
            if code == 0 and status == QProcess.ExitStatus.NormalExit and re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", address):
                self.host.setText(address)
                self.status.setText(f"OTA ready. {self.eui} replied at {address}. Start the upload now.")
            elif status == QProcess.ExitStatus.NormalExit and code == 4:
                self.status.setText("Host name not resolved yet. Try again after Wi-Fi connects or enter the ESP32 IP address.")
            elif status == QProcess.ExitStatus.NormalExit and code == 5:
                self.status.setText("No reply yet. Check the IP address and try again after the next uplink and Wi-Fi connection.")
            else:
                self.status.setText("No matching reply. Check the log, IP address and OTA window. No upload started.")
        elif code or status != QProcess.ExitStatus.NormalExit:
            self.status.setText("Operation failed. Check the log and device status before retrying.")
        elif self.pending == "queue":
            try:
                result = json.loads(bytes(self.process.readAllStandardOutput()))
            except ValueError:
                result = {}
            self.status.setText("Queued. After the next uplink, wait for Wi-Fi and select Check OTA host."
                                if result.get("queue_id") else result.get("message") or result.get("error")
                                or "Queue status unknown. Check ChirpStack.")
        elif self.pending == "upload":
            self.verified.show()
            self.status.setText("Firmware boot verified. Check new uplinks in ChirpStack.")
        self.busy("")

    def reject(self):
        if self.pending not in ("queue", "probe", "upload", "save"):
            self.timer.stop()
            super().reject()
