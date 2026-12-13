import json
import sys
from uuid import UUID

from PySide6.QtCore import QProcess, QSettings, Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QPushButton,
)


class SettingsDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.setMinimumWidth(530)
        form = QFormLayout(self)
        self.preferences = QSettings("LoRaWAN Device Manager", "Bench")
        self.address = self.field(
            form, "ChirpStack gRPC address",
            "Enter host:port, for example chirpstack.local:8080. ChirpStack v4 includes gRPC. "
            "If using a reverse proxy, it must forward gRPC over HTTP/2.",
        )
        self.tenant = self.field(
            form, "Tenant ID",
            "Open the tenant in ChirpStack and copy its UUID from the browser URL.",
        )
        self.token = self.field(
            form, "API key",
            "In ChirpStack, open the target tenant, choose API Keys and create a key. "
            "Paste the token here. A separate REST service is unnecessary.",
            secret=True,
        )
        self.tls = QCheckBox("Use TLS")
        self.tls.setToolTip("Enable for a TLS-enabled gRPC endpoint trusted by this computer.")
        form.addRow(self.tls)
        self.test_button = QPushButton("Test connection")
        self.test_button.clicked.connect(self.test_connection)
        form.addRow(self.test_button)

        self.application = QComboBox()
        self.application.setToolTip("The ChirpStack application that will contain the device.")
        form.addRow("Application", self.application)
        self.profile = QComboBox()
        self.profile.setToolTip("Select the device profile and codec appropriate for the firmware payload.")
        form.addRow("Device profile", self.profile)
        self.status = QLabel("Create a tenant API key in ChirpStack to get started.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        form.addRow(self.status)

        self.ssid = self.field(form, "OTA Wi-Fi SSID", "The existing Wi-Fi network the ESP32 joins during an update.")
        self.wifi_password = self.field(form, "Wi-Fi password", "The password for that Wi-Fi network.", secret=True)
        self.ota_password = self.field(
            form, "OTA password", "The separate password used by ArduinoOTA to authenticate the updater.",
            secret=True,
        )
        note = QLabel("Passwords and API keys stay in this session. USB provisioning will use them in a later version.")
        note.setWordWrap(True)
        form.addRow(note)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        form.addRow(close)

        self.address.setText(self.preferences.value("address", ""))
        self.tenant.setText(self.preferences.value("tenant", ""))
        self.ssid.setText(self.preferences.value("ssid", ""))
        self.tls.setChecked(self.preferences.value("tls", True, type=bool))
        for field in (self.address, self.tenant, self.token):
            field.textChanged.connect(self.clear_catalog)
        self.tls.toggled.connect(self.clear_catalog)
        self.finished.connect(self.save_preferences)

        self.process = QProcess(self)
        self.process.started.connect(self.send_request)
        self.process.finished.connect(self.show_catalog)
        self.process.errorOccurred.connect(self.process_error)

    @staticmethod
    def field(form, label, tooltip, secret=False):
        field = QLineEdit()
        if secret:
            field.setEchoMode(QLineEdit.EchoMode.Password)
        field.setToolTip(tooltip)
        form.addRow(label, field)
        form.labelForField(field).setToolTip(tooltip)
        return field

    def clear_catalog(self):
        self.application.clear()
        self.profile.clear()
        self.status.setText("Test the connection to load applications and device profiles.")

    def save_preferences(self):
        self.preferences.setValue("address", self.address.text())
        self.preferences.setValue("tenant", self.tenant.text())
        self.preferences.setValue("ssid", self.ssid.text())
        self.preferences.setValue("tls", self.tls.isChecked())

    def set_connection_fields_enabled(self, enabled):
        for widget in (self.test_button, self.address, self.tenant, self.token, self.tls):
            widget.setEnabled(enabled)

    def test_connection(self):
        self.clear_catalog()
        address = self.address.text().strip()
        token = self.token.text().strip()
        try:
            tenant = str(UUID(self.tenant.text().strip()))
        except ValueError:
            self.status.setText("Enter the tenant UUID from ChirpStack.")
            return
        if not address or "://" in address or not token:
            self.status.setText("Enter the gRPC address as host:port and paste a tenant API key.")
            return
        self.request = dict(address=address, tenant=tenant, token=token, tls=self.tls.isChecked())
        self.set_connection_fields_enabled(False)
        self.status.setText("Contacting ChirpStack…")
        self.process.start(sys.executable, ["-m", "lorawan_manager.chirpstack"])

    def send_request(self):
        self.process.write(json.dumps(self.request).encode())
        self.request = None
        self.process.closeWriteChannel()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.request = None
            self.set_connection_fields_enabled(True)
            self.status.setText("Could not start the connection test.")

    def show_catalog(self, code, exit_status):
        self.set_connection_fields_enabled(True)
        output = bytes(self.process.readAllStandardOutput())
        if code != 0 or exit_status != QProcess.ExitStatus.NormalExit:
            self.status.setText("Connection test failed. Reinstall the app with its GUI dependencies.")
            return
        try:
            result = json.loads(output)
        except ValueError:
            self.status.setText("The connection test returned an invalid response.")
            return
        if "error" in result:
            hint = {
                "UNAUTHENTICATED": "Check the API key.",
                "PERMISSION_DENIED": "Check that the API key belongs to the selected tenant.",
                "UNAVAILABLE": "Check the address, port, firewall and TLS setting.",
                "DEADLINE_EXCEEDED": "Check that the gRPC endpoint is reachable from this computer.",
                "NOT_FOUND": "Check the tenant UUID.",
            }.get(result["error"], "Check the tenant and gRPC endpoint.")
            self.status.setText(f"ChirpStack returned {result['error']}. {hint}")
            return
        for combo, key in ((self.application, "applications"), (self.profile, "profiles")):
            for name, identifier in result[key]:
                combo.addItem(name, identifier)
        self.status.setText(
            f"Connected. Found {self.application.count()} applications and "
            f"{self.profile.count()} device profiles."
        )
