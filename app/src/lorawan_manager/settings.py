import json
import sys
from uuid import UUID

import keyring
from keyring.errors import KeyringError

from PySide6.QtCore import QProcess, QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)


from .passwords import password_field
from .ssid import checked_ssid, ssid_hint
from .chirpstack import PROFILE_NAME, codec_script, downlink_payload


KEYRING_SERVICE = "LoRaWAN Device Manager: ChirpStack"


OTA_SERVICE = "LoRaWAN Device Manager: OTA"


class SettingsDialog(QDialog):
    inventory_ready = Signal(str, dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("ChirpStack connections")
        self.setMinimumWidth(520)
        self.resize(760, 650)
        layout = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll)
        contents = QWidget()
        scroll.setWidget(contents)
        pages = QVBoxLayout(contents)
        self.general = QWidget()
        self.drain = QWidget()
        pages.addWidget(self.general)
        pages.addWidget(self.drain)
        self.drain.hide()
        form = QFormLayout(self.general)
        drain_form = QFormLayout(self.drain)
        for page in (form, drain_form):
            page.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.drain_server = QLabel()
        self.drain_server.setTextFormat(Qt.TextFormat.PlainText)
        self.drain_server.setWordWrap(True)
        drain_form.addRow("Active connection", self.drain_server)
        self.preferences = QSettings("LoRaWAN Device Manager", "Bench")
        self.connections = QComboBox()
        self.connections.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.connections.setMinimumContentsLength(22)
        self.connections.addItem("Current / new connection", "")
        self.connections.activated.connect(self.select_server)
        self.connections.setToolTip("Select a saved connection or choose the first entry to enter a new server.")
        form.addRow("Saved connections", self.connections)
        self.address = self.field(
            form, "ChirpStack gRPC address",
            "Enter IP:port without http:// or https://, for example 192.168.1.10:8080. ChirpStack v4 includes gRPC. "
            "If using a reverse proxy, it must forward gRPC over HTTP/2.",
        )
        self.address.textEdited.connect(lambda: self.connections.setCurrentIndex(0))
        self.address.setPlaceholderText("192.168.1.10:8080")
        self.tenant = self.field(
            form, "Tenant ID",
            "Open the tenant in ChirpStack and copy its UUID from the browser URL.",
        )
        self.tenant.textEdited.connect(lambda: self.connections.setCurrentIndex(0))
        self.token = self.field(
            form, "API key",
            "In ChirpStack, open the target tenant, choose API Keys and create a key. "
            "Paste the token here. A separate REST service is unnecessary.",
            secret=True,
        )
        self.remember_token = QCheckBox("Remember API key")
        self.remember_token.setToolTip(
            "Store the key in the system credential store for this server, TLS setting and tenant. "
            "Uncheck and apply to remove a saved key for this connection."
        )
        self.save_key = QPushButton("Apply API key preference")
        self.save_key.clicked.connect(self.save_token)
        form.addRow(self.remember_token, self.save_key)
        self.tls = QCheckBox("Use TLS")
        self.tls.setToolTip("Enable for a TLS-enabled gRPC endpoint trusted by this computer.")
        form.addRow(self.tls)
        self.test_button = QPushButton("Test connection")
        self.test_button.clicked.connect(self.test_connection)
        self.refresh = QPushButton("Refresh inventory")
        self.refresh.setToolTip("Read all applications and devices for this tenant and cache the snapshot locally.")
        self.refresh.clicked.connect(self.refresh_inventory)
        form.addRow(self.test_button, self.refresh)

        self.application = QComboBox()
        self.application.setToolTip("Application groups registered devices and their integrations. One application can contain devices with different profiles.")
        drain_form.addRow("Application", self.application)
        self.profile = QComboBox()
        self.profile.setToolTip("Each device uses a tenant-level device profile. The profile defines its LoRaWAN settings and payload codec.")
        drain_form.addRow("Device profile", self.profile)
        self.check_button = QPushButton("Check drain profile")
        self.check_button.setToolTip("Checks the drain bench radio settings and the known v1 JavaScript codec.")
        self.check_button.clicked.connect(self.check_profile)
        drain_form.addRow(self.check_button)
        self.create_button = QPushButton("Create drain bench profile…")
        self.create_button.setToolTip("Preview and confirm a new tenant profile with the tested JavaScript codec.")
        self.create_button.clicked.connect(self.create_profile)
        drain_form.addRow(self.create_button)
        copy_codec = QPushButton("Copy drain decoder")
        copy_codec.setToolTip("Paste this decoder into Custom JavaScript in ChirpStack if creating the profile manually.")
        copy_codec.clicked.connect(self.copy_codec)
        drain_form.addRow(copy_codec)
        self.status = QLabel("Create a tenant API key in ChirpStack to get started.")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)

        self.load_button = QPushButton("Load devices for downlink")
        self.load_button.setToolTip("Lists registered devices in the selected application that use the verified profile.")
        self.load_button.clicked.connect(self.load_devices)
        drain_form.addRow(self.load_button)
        self.device = QComboBox()
        drain_form.addRow("Downlink device", self.device)
        self.command = QComboBox()
        self.command.addItem("Change transmit interval", "interval")
        self.command.addItem("Start Wi-Fi OTA mode", "ota")
        drain_form.addRow("Command", self.command)
        self.value = QSpinBox()
        drain_form.addRow("Command value", self.value)
        self.command.currentIndexChanged.connect(self.update_command_value)
        self.update_command_value()
        self.queue_button = QPushButton("Queue downlink…")
        self.queue_button.setToolTip("Queues a command on fPort 1. The device receives it after a later uplink.")
        self.queue_button.clicked.connect(self.queue_downlink)
        drain_form.addRow(self.queue_button)

        self.ssid = self.field(form, "OTA Wi-Fi SSID", "The existing Wi-Fi network the ESP32 joins during an update.")
        self.ssid_hint = ssid_hint(form, self.ssid)
        self.wifi_password = password_field(form, "Wi-Fi password", "The password for this Wi-Fi network.")
        self.ota_password = password_field(form, "OTA password", "The separate password for ArduinoOTA.")
        save_wifi = QPushButton("Save Wi-Fi and OTA passwords")
        save_wifi.setToolTip("Store one network in the system credential store. Replaces the previous network. "
                             "Use Build / USB → Wi-Fi OTA to write them to the board.")
        save_wifi.clicked.connect(self.save_wifi)
        forget_wifi = QPushButton("Forget saved passwords")
        forget_wifi.setToolTip("Remove the saved Wi-Fi and OTA passwords. The API key is separate.")
        forget_wifi.clicked.connect(self.forget_wifi)
        form.addRow(forget_wifi, save_wifi)
        self.wifi_status = QLabel("Passwords are session-only until saved in the system credential store.")
        self.wifi_status.setWordWrap(True)
        form.addRow(self.wifi_status)
        close = QPushButton("Close")
        close.clicked.connect(self.close)
        layout.addWidget(close)

        self.address.setText(self.preferences.value("address", ""))
        self.tenant.setText(self.preferences.value("tenant", ""))
        self.ssid.setText(self.preferences.value("ssid", ""))
        self.ssid.textChanged.connect(self.load_wifi)
        self.load_wifi()
        self.tls.setChecked(self.preferences.value("tls", True, type=bool))
        for field in (self.address, self.tenant, self.token):
            field.textChanged.connect(self.clear_catalog)
        self.tls.toggled.connect(self.clear_catalog)
        self.finished.connect(self.save_preferences)

        self.connected = False
        self.compatible = False
        self.can_create = False
        self.busy = False
        self.operation = None
        self.profile.currentIndexChanged.connect(self.profile_changed)
        self.application.currentIndexChanged.connect(self.clear_devices)
        self.device.currentIndexChanged.connect(self.update_actions)

        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(parent.project))
        self.process.started.connect(self.send_request)
        self.process.finished.connect(self.show_catalog)
        self.process.errorOccurred.connect(self.process_error)
        self.update_actions()
        self.token_scope = None
        self.address.editingFinished.connect(self.refresh_token)
        self.tenant.editingFinished.connect(self.refresh_token)
        self.tls.toggled.connect(self.refresh_token)
        self.refresh_token()

    def open_connections(self):
        self.setWindowTitle("ChirpStack connections")
        self.drain.hide()
        self.general.show()
        if self.connected and not self.busy:
            self.status.setText("Connected. Refresh inventory to update the device list.")
        self.open()

    def open_drain(self):
        self.setWindowTitle("Drain tools")
        self.general.hide()
        self.drain.show()
        self.drain_server.setText(self.credential_scope() if self.connected else "Offline")
        if not self.busy:
            self.status.setText("Select the target application and verify the drain profile."
                                if self.connected else "Run Test connection in ChirpStack connections first.")
        self.open()

    def load_wifi(self):
        self.wifi_password.clear()
        self.ota_password.clear()
        self.wifi_status.setText("Passwords are session-only until saved.")
        try:
            name = checked_ssid(self.ssid.text())
        except ValueError:
            return
        if name != self.preferences.value("saved_wifi_ssid", ""):
            return
        try:
            record = json.loads(keyring.get_password(OTA_SERVICE, "default") or "{}")
            if not isinstance(record, dict) or record.get("ssid") != name:
                raise ValueError
            self.wifi_password.setText(record["wifi"])
            self.ota_password.setText(record["ota"])
        except (KeyringError, ValueError, TypeError, KeyError):
            self.wifi_status.setText("Could not load saved credentials. Check your system credential store.")
            return
        self.wifi_status.setText("Wi-Fi and OTA credentials restored from the system credential store.")

    def save_wifi(self):
        try:
            ssid = checked_ssid(self.ssid.text())
        except ValueError as error:
            self.wifi_status.setText(str(error))
            return
        wifi, ota = self.wifi_password.text(), self.ota_password.text()
        if not ssid or not (wifi or ota):
            self.wifi_status.setText("Enter the SSID and at least one password.")
            return
        try:
            keyring.set_password(
                OTA_SERVICE,
                "default",
                json.dumps(dict(ssid=ssid, wifi=wifi, ota=ota))
            )
        except KeyringError:
            self.wifi_status.setText(
                "Could not save credentials. Passwords remain in this session only."
            )
            return
        self.preferences.setValue("saved_wifi_ssid", ssid)
        self.ssid.setText(ssid)
        self.save_preferences()
        self.wifi_status.setText(
            "Wi-Fi and OTA credentials saved in the system credential store."
        )


    def forget_wifi(self):
        try:
            if keyring.get_password(OTA_SERVICE, "default") is not None:
                keyring.delete_password(OTA_SERVICE, "default")
        except KeyringError:
            self.wifi_status.setText("Could not remove saved credentials. Check the system credential store.")
            return
        self.preferences.remove("saved_wifi_ssid")
        self.wifi_password.clear()
        self.ota_password.clear()
        self.wifi_status.setText("Saved Wi-Fi and OTA passwords removed.")

    def select_server(self, index):
        scope = self.connections.itemData(index)
        transport, address, tenant = scope.split("|") if scope else ("tls", "", "")
        self.address.setText(address)
        self.tenant.setText(tenant)
        self.tls.setChecked(transport == "tls")
        self.refresh_token()

    def refresh_inventory(self):
        self.clear_catalog()
        self.start_operation("inventory")

    def credential_scope(self):
        try:
            tenant = str(UUID(self.tenant.text().strip()))
        except ValueError:
            return None
        address = self.address.text().strip().lower()
        if not address or "://" in address:
            return None
        return f"{'tls' if self.tls.isChecked() else 'plain'}|{address}|{tenant}"

    def refresh_token(self):
        scope = self.credential_scope()
        if scope == self.token_scope:
            return
        self.token_scope = scope
        self.token.clear()
        self.remember_token.setChecked(False)
        if scope:
            try:
                token = keyring.get_password(KEYRING_SERVICE, scope)
            except KeyringError:
                return
            if token:
                self.token.setText(token)
                self.remember_token.setChecked(True)

    def save_token(self):
        scope = self.credential_scope()
        if scope is None:
            self.status.setText("Enter the server address and tenant UUID first.")
            return
        token = self.token.text().strip()
        if self.remember_token.isChecked() and not token:
            self.status.setText("Enter an API key to remember.")
            return
        try:
            if self.remember_token.isChecked():
                keyring.set_password(KEYRING_SERVICE, scope, token)
            elif keyring.get_password(KEYRING_SERVICE, scope) is not None:
                keyring.delete_password(KEYRING_SERVICE, scope)
        except KeyringError:
            self.status.setText("The system credential store could not save or remove the key. It is still available in this session.")
            return
        self.token_scope = scope
        self.save_preferences()
        self.status.setText("API key saved in the system credential store." if self.remember_token.isChecked()
                            else "API key is kept only for this session.")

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
        self.connected = False
        self.application.clear()
        self.profile.clear()
        self.profile_changed()
        self.status.setText("Test the connection to load applications and device profiles.")

    def save_preferences(self):
        self.preferences.setValue("address", self.address.text())
        self.preferences.setValue("tenant", self.tenant.text())
        try:
            name = checked_ssid(self.ssid.text()) if self.ssid.text() else ""
        except ValueError:
            pass  # Keep the last valid preference while editing.
        else:
            self.preferences.setValue("ssid", name)
        self.preferences.setValue("tls", self.tls.isChecked())

    def update_actions(self):
        for widget in (self.refresh, self.connections, self.test_button, self.address, self.tenant, self.token, self.tls,
                       self.application, self.profile, self.save_key, self.remember_token):
            widget.setEnabled(not self.busy)
        self.check_button.setEnabled(not self.busy and bool(self.profile.currentData()))
        self.create_button.setEnabled(not self.busy and self.connected and self.can_create)
        self.load_button.setEnabled(not self.busy and self.compatible and bool(self.application.currentData()))
        self.device.setEnabled(not self.busy)
        self.queue_button.setEnabled(not self.busy and self.compatible and bool(self.device.currentData()))

    def profile_changed(self):
        self.compatible = False
        self.can_create = not self.profile.currentData()
        self.clear_devices()
        if self.profile.currentData() and not self.busy:
            self.status.setText("Check the selected profile before use.")

    def clear_devices(self):
        self.device.clear()
        self.update_actions()

    def update_command_value(self):
        if self.command.currentData() == "interval":
            self.value.setRange(60, 65535)
            self.value.setValue(60)
            self.value.setSuffix(" s")
            self.value.setToolTip("The sleep interval is stored by the device. It is encoded as two bytes.")
        else:
            self.value.setRange(1, 255)
            self.value.setValue(5)
            self.value.setSuffix(" min")
            self.value.setToolTip("Time the device allows for Wi-Fi OTA after its next wake following receipt.")

    def test_connection(self):
        self.clear_catalog()
        self.start_operation("catalog")

    def check_profile(self):
        self.clear_devices()
        self.compatible = False
        self.can_create = False
        self.start_operation("check", profile=self.profile.currentData())

    def create_profile(self):
        message = (
            f"Create {PROFILE_NAME} in this tenant?\n\n"
            "EU868 · OTAA · Class A · LoRaWAN 1.0.4 · RP002-1.0.3\n"
            "Expected uplink interval: 60 s\n"
            "JavaScript codec: 00 32 → dry, 01 32 → wet (both 50% battery)"
        )
        if QMessageBox.question(self, "Create device profile", message,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.start_operation("create")

    def copy_codec(self):
        try:
            QApplication.clipboard().setText(codec_script())
        except OSError:
            self.status.setText("Could not read the bundled drain decoder.")
        else:
            self.status.setText("Drain decoder copied.")

    def load_devices(self):
        self.clear_devices()
        self.start_operation("devices", profile=self.profile.currentData(),
                             application=self.application.currentData())

    def queue_downlink(self):
        command, value = self.command.currentData(), self.value.value()
        payload = downlink_payload(command, value).hex(" ").upper()
        message = (f"Queue {self.command.currentText()} for {self.device.currentText()}?\n"
                   f"fPort 1 · {payload}\n\n"
                   "Delivery can occur after a later uplink. Existing queue items are preserved.")
        if QMessageBox.question(self, "Queue downlink", message,
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.start_operation("enqueue", profile=self.profile.currentData(),
                                 application=self.application.currentData(), dev_eui=self.device.currentData(),
                                 command=command, value=value)

    def start_operation(self, operation, **options):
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
        self.operation = operation
        self.request = dict(address=address, tenant=tenant, token=token, tls=self.tls.isChecked(),
                            operation=operation, **options)
        self.busy = True
        self.update_actions()
        self.status.setText("Contacting ChirpStack…")
        self.process.start(sys.executable, ["-m", "lorawan_manager.chirpstack"])

    def send_request(self):
        self.process.write(json.dumps(self.request).encode())
        self.request = None
        self.process.closeWriteChannel()

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.request = None
            self.busy = False
            self.update_actions()
            self.status.setText("Could not start the connection test.")

    def show_catalog(self, code, exit_status):
        self.busy = False
        self.update_actions()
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
        if "message" in result:
            self.status.setText(result["message"])
            return
        if self.operation == "inventory":
            scope = self.credential_scope()
            self.inventory_ready.emit(scope, result)
            self.connections.setCurrentIndex(self.connections.findData(scope))
        if self.operation in ("catalog", "inventory"):
            self.connected = True
            for combo, key in ((self.application, "applications"), (self.profile, "profiles")):
                combo.addItem("Select…", None)
                for name, identifier in result[key]:
                    combo.addItem(name, identifier)
            self.status.setText(
                f"Connected. Found {len(result['applications'])} applications and "
                f"{len(result['profiles'])} device profiles."
            )
        elif self.operation == "check":
            self.compatible = result["compatible"]
            self.can_create = not self.compatible
            self.status.setText(result["reason"])
        elif self.operation == "create":
            index = self.profile.findData(result["profile"])
            if index < 0:
                self.profile.addItem(PROFILE_NAME, result["profile"])
                index = self.profile.count() - 1
            self.profile.setCurrentIndex(index)
            self.compatible = True
            self.can_create = False
            self.status.setText("Compatible profile selected." if result["reused"] else "Bench profile created and selected.")
        elif self.operation == "devices":
            self.device.addItem("Select…", None)
            for name, identifier in result["devices"]:
                self.device.addItem(f"{name} ({identifier})", identifier)
            self.status.setText(f"Found {len(result['devices'])} matching registered devices.")
        elif self.operation == "enqueue":
            self.status.setText(f"Queued ({result['queue_id']}). Waiting for delivery and device verification.")
        self.update_actions()
