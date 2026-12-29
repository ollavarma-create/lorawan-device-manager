from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit, QSpinBox,
)

from .inventory import pin_defaults, validate_pins


class TargetFields:
    def add_targets(self, form):
        self.server = QComboBox()
        self.server.addItem("Offline", "")
        for scope in self.servers:
            self.server.addItem(scope, scope)
        form.addRow("Server and tenant", self.server)
        self.application = QComboBox()
        self.profile = QComboBox()
        form.addRow("Target application", self.application)
        form.addRow("Target device profile", self.profile)
        self.server.currentIndexChanged.connect(self.targets)
        self.server.setToolTip("Choose a server to load its applications and profiles.")
        self.application.setToolTip("Choose the application that will contain the device.")
        self.profile.setToolTip("Choose a profile with the matching payload decoder.")
        if not self.servers:
            form.addRow(QLabel("Open ChirpStack connections and run Test connection or Refresh inventory."))
        self.targets()

    def targets(self):
        catalog = self.servers.get(self.server.currentData(), {})
        for box, key in [(self.application, "applications"), (self.profile, "profiles")]:
            box.clear()
            box.addItem("Select later", "")
            for name, identifier in catalog.get(key, []):
                box.addItem(name, identifier)


class TargetDialog(QDialog, TargetFields):
    def __init__(self, parent, servers, plan):
        super().__init__(parent)
        self.setWindowTitle("ChirpStack target · local plan")
        self.servers = servers
        form = QFormLayout(self)
        self.add_targets(form)
        for widget, key in [(self.server, "scope"), (self.application, "application"),
                            (self.profile, "profile")]:
            index = widget.findData(plan[key])
            if index < 0:
                widget.addItem(f"Unavailable ({plan[key]})", plan[key])
                index = widget.count() - 1
            widget.setCurrentIndex(index)
        note = QLabel("Save updates the local plan only. Register the DevEUI in ChirpStack "
                      "and configure JoinEUI and AppKey in mcp9808.local.h separately.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)


class DeviceEditor(QDialog, TargetFields):
    def __init__(self, parent, data, servers, plan=None, clone=False):
        super().__init__(parent)
        self.setWindowTitle("Edit device plan" if plan and not clone else "New device")
        self.setMinimumWidth(490)
        self.data = data
        self.servers = servers
        form = QFormLayout(self)
        self.name = QLineEdit()
        form.addRow("Device name", self.name)
        self.template = self.combo(form, "Starting template", data["devices"])
        self.template.setToolTip("Changing the starting template resets hardware and interval defaults.")
        self.board = self.combo(form, "Hardware", data["boards"])
        self.board.setToolTip("Changing the board resets the power policy and suggested GPIO assignments.")
        self.power = QComboBox()
        self.power.addItems(data["power"])
        self.power.setToolTip("Power policy is a design choice. Check measured sleep current on the final board.")
        form.addRow("Power policy", self.power)
        self.sensor = self.combo(form, "Sensor", data["sensors"])
        self.sensor.setToolTip("Changing the sensor resets payload and GPIO suggestions.")
        self.encoding = QComboBox()
        form.addRow("Payload", self.encoding)
        self.seconds = QSpinBox()
        self.seconds.setRange(60, 65535)
        self.seconds.setSuffix(" s")
        form.addRow("Sleep interval", self.seconds)
        self.pins = QLineEdit()
        self.pins.setToolTip("Edit the suggested pin assignments using role=GPIO, separated by commas.")
        form.addRow("GPIO assignments", self.pins)
        self.wiring = QLabel()
        self.wiring.setWordWrap(True)
        self.pins.textChanged.connect(self.wiring.setText)
        form.addRow(self.wiring)
        self.hardware = QLabel()
        self.hardware.setWordWrap(True)
        form.addRow(self.hardware)
        self.add_targets(form)
        self.notice = QLabel()
        self.notice.setWordWrap(True)
        form.addRow(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.template.currentIndexChanged.connect(self.defaults)
        self.board.currentIndexChanged.connect(self.board_changed)
        self.sensor.currentIndexChanged.connect(self.sensor_changed)
        self.defaults()
        if plan:
            for widget, key in [(self.template, "template"), (self.board, "board"),
                                (self.sensor, "sensor"), (self.encoding, "encoding"),
                                (self.server, "scope"), (self.application, "application"),
                                (self.profile, "profile")]:
                index = widget.findData(plan[key])
                if index < 0:
                    widget.addItem(f"Unavailable ({plan[key]})", plan[key])
                    index = widget.count() - 1
                widget.setCurrentIndex(index)
            self.name.setText(plan["name"] + (" copy" if clone else ""))
            self.power.setCurrentText(plan["power"])
            self.seconds.setValue(plan["seconds"])
            self.set_pins(plan["pins"])

    @staticmethod
    def combo(form, title, items):
        combo = QComboBox()
        for key, item in items.items():
            combo.addItem(item["name"], key)
        form.addRow(title, combo)
        return combo

    def defaults(self):
        spec = self.data["devices"][self.template.currentData()]
        self.board.setCurrentIndex(self.board.findData(spec["board"]))
        self.sensor.setCurrentIndex(self.sensor.findData(spec["sensor"]))
        self.board_changed()
        self.sensor_changed()
        self.seconds.setValue(spec["seconds"])
        self.notice.setText(f"Template: {spec['status']}. Saving creates a local plan only.")

    def board_changed(self):
        board = self.data["boards"][self.board.currentData()]
        self.power.setCurrentText(board["power"])
        self.suggest_pins()

    def sensor_changed(self):
        self.encoding.clear()
        for key, fmt in self.data["sensors"][self.sensor.currentData()]["formats"].items():
            self.encoding.addItem(f"{fmt['label']} · {fmt['bytes']} bytes · {key}", key)
        self.suggest_pins()

    def suggest_pins(self):
        if self.sensor.currentData() == "mcp9808":
            self.hardware.setText("RFM95W EU868 · USB bench · temperature only")
        else:
            board = self.data["boards"][self.board.currentData()]
            self.hardware.setText(f"{self.data['radio']['name']} · {self.data['batteries'][board['battery']]['name']}")
        self.set_pins(pin_defaults(self.data, self.board.currentData(), self.sensor.currentData()))

    def set_pins(self, pins):
        self.pins.setText(", ".join(f"{key}={pin}" for key, pin in pins.items()))

    def accept(self):
        board = self.board.currentData()
        sensor = self.sensor.currentData()
        expected = pin_defaults(self.data, board, sensor)
        try:
            parts = self.pins.text().split(",")
            pairs = [part.strip().split("=") for part in parts]
            pins = {role.strip(): int(pin) for role, pin in pairs}
            if pins.keys() != expected.keys() or len(parts) != len(expected):
                raise ValueError
        except ValueError:
            self.notice.setText("Enter each required GPIO role once: " + ", ".join(expected))
            return
        error = validate_pins(pins)
        if error or not self.name.text().strip():
            self.notice.setText(error or "Enter a device name.")
            return
        self.plan = dict(name=self.name.text().strip(), template=self.template.currentData(),
                         board=board, sensor=sensor, power=self.power.currentText(), pins=pins,
                         encoding=self.encoding.currentData(), seconds=self.seconds.value(),
                         scope=self.server.currentData(), application=self.application.currentData(),
                         profile=self.profile.currentData())
        super().accept()
