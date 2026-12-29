"""Build and upload a saved MCP9808 bench plan."""

from pathlib import Path
import sys

import serial
from PySide6.QtCore import QTimer, QProcess, QProcessEnvironment, Qt
from PySide6.QtGui import QCloseEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QComboBox, QDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)
from serial.tools import list_ports

from .inventory import validate_pins
from .provision import ProvisionDialog
from .ota import OtaDialog
from .usb_ports import check_access, port_choices, upload_error


def build_flags(plan):
    if (plan["board"], plan["sensor"], plan["power"], plan["encoding"]) != (
        "devkit", "mcp9808", "Normal", "mcp9808-v1"
    ):
        raise ValueError("Select the development board, MCP9808 and Normal power.")
    pins = plan["pins"]
    if set(pins) != {"SDA", "SCL", "SCK", "MISO", "MOSI", "NSS", "RESET", "DIO0", "DIO1"}:
        raise ValueError("Review the MCP9808 and RFM95W pin assignments.")
    error = validate_pins(pins)
    if error:
        raise ValueError(error)
    seconds = plan["seconds"]
    if not isinstance(seconds, int) or not 60 <= seconds <= 65535:
        raise ValueError("Set the interval to 60–65535 seconds.")
    flags = [f"-DBENCH_INTERVAL={seconds}"]
    flags.extend(f"-DMCP_PIN_{role}={pin}" for role, pin in pins.items())
    return " ".join(flags)


class TemperatureBench(QDialog):
    def __init__(self, parent, project: Path, plan, choose_target=None, settings=None, save=None):
        super().__init__(parent)
        self.setWindowTitle(f"MCP9808 bench · {plan['name']}")
        self.resize(690, 480)
        self.plan, self.settings, self.save = plan, settings, save
        self.wizard = None
        self.ota_dialog = None
        self.project = project
        self.binary = project / "firmware/.pio/build/mcp9808_bench/firmware.bin"
        layout = QVBoxLayout(self)
        pins = " · ".join(f"{key} {pin}" for key, pin in plan["pins"].items())
        wiring = QLabel(f"3.3 V · common GND · MCP9808 at 0x18 · {plan['seconds']} s\n{pins}")
        wiring.setWordWrap(True)
        layout.addWidget(wiring)
        note = QLabel("Connect the 868 MHz antenna before powering the radio. "
                      "Upload once, start the monitor and use Provision device to install OTAA keys.")
        note.setWordWrap(True)
        layout.addWidget(note)
        if choose_target:
            target = QPushButton("ChirpStack application and profile…")
            target.setToolTip("Select the target for this local plan. Use Provision device to register.")
            target.clicked.connect(choose_target)
            layout.addWidget(target)
        copy = QPushButton("Copy MCP9808 ChirpStack decoder")
        copy.setToolTip("Use the Custom JavaScript codec in a dedicated MCP9808 EU868 device profile.")
        copy.clicked.connect(self.copy_decoder)
        layout.addWidget(copy)
        self.build = QPushButton("Build MCP9808 firmware")
        self.build.clicked.connect(self.start_build)
        layout.addWidget(self.build)
        self.port = QComboBox()
        self.port.setEditable(True)
        self.port.addItems(port_choices(list_ports.comports()))
        self.port.setToolTip("Select the board's USB port, such as /dev/ttyUSB0 or /dev/ttyACM0. "
                             "Legacy ttyS ports are hidden. You can enter a port manually.")
        self.port.setCurrentIndex(-1)
        self.port.lineEdit().setPlaceholderText("Select or enter a USB port")
        layout.addWidget(self.port)
        self.upload = QPushButton("Build and upload via USB…")
        self.upload.clicked.connect(self.confirm_upload)
        layout.addWidget(self.upload)
        self.serial = None
        self.poll = QTimer(self)
        self.poll.setInterval(50)
        self.poll.timeout.connect(self.read_serial)
        self.monitor = QPushButton("Start serial monitor · 115200 baud")
        self.monitor.setToolTip("Read ESP32 output over USB. Press EN to see DevEUI, radio and sensor startup. "
                                "Close any other serial monitor first.")
        self.monitor.clicked.connect(self.toggle_monitor)
        layout.addWidget(self.monitor)
        self.provision = QPushButton("Provision device…")
        self.provision.setToolTip("Run Test connection first. Read DevEUI over USB, check the profile "
                                  "and confirm before registering a new device.")
        self.provision.clicked.connect(self.open_provision)
        self.ota = QPushButton("Wi-Fi OTA…")
        self.ota.setToolTip("Store Wi-Fi credentials over USB, open a timed OTA window and upload firmware.")
        self.ota.clicked.connect(self.open_ota)
        maintenance = QHBoxLayout()
        maintenance.addWidget(self.provision)
        maintenance.addWidget(self.ota)
        layout.addLayout(maintenance)
        row = QHBoxLayout()
        self.indicators = {}
        for name in ("ESP32", "MCP9808", "RFM95W", "OTAA", "ChirpStack"):
            label = QLabel()
            self.indicators[name] = label
            row.addWidget(label)
        layout.addLayout(row)
        self.reset_indicators()
        self.status = QLabel("Ready")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log)
        self.process = QProcess(self)
        self.process.setWorkingDirectory(str(project))
        environment = QProcessEnvironment.systemEnvironment()
        environment.insert("PLATFORMIO_BUILD_FLAGS", build_flags(plan))
        self.process.setProcessEnvironment(environment)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read_log)
        self.process.finished.connect(self.done_build)
        self.process.errorOccurred.connect(self.process_error)

    def reset_indicators(self):
        for name in self.indicators:
            self.indicate(name, None, "Waiting")

    def indicate(self, name, ok, detail):
        label = self.indicators[name]
        icon, color = {True: ("✓", "#188943"), False: ("✗", "#da4539"),
                       None: ("○", "#948359")}[ok]
        label.setText(f"{icon} {name} {detail}")
        label.setStyleSheet(f"border-bottom: 3px solid {color}; padding: 3px")

    def handle_line(self, line):
        if line.startswith("MCP9808 bench |") or line.startswith("[USB1] ") and " READY " in line:
            self.indicate("ESP32", True, "OK")
        elif line.startswith("[RFM95W] begin "):
            self.indicate("RFM95W", line.endswith(" 0"), line.split()[-1][:6])
        elif line.startswith("[MCP9808] "):
            valid = " C | fPort 2 | " in line
            self.indicate("MCP9808", valid, line.split()[1][:9] + " °C" if valid else "Error")
        elif line.startswith("[OTAA] "):
            if "No key" in line:
                self.indicate("OTAA", None, "No key")
            else:
                joined = line == "[OTAA] Joined"
                self.indicate("OTAA", joined, "Joined" if joined else "Failed")
        if self.wizard:
            self.wizard.receive(line)

        if self.ota_dialog:
            self.ota_dialog.receive(line)

    def open_ota(self):
        self.ota_dialog = OtaDialog(self)
        self.ota_dialog.exec()
        self.ota_dialog.deleteLater()
        self.ota_dialog = None

    def open_provision(self):
        if not self.settings or not self.settings.connected or not self.settings.credential_scope():
            self.status.setText("Open ChirpStack connections and run Test connection before provisioning.")
            return
        if self.serial is None:
            self.toggle_monitor()
        if self.serial is None:
            return
        self.wizard = ProvisionDialog(self, self.plan, self.settings, self.save)
        self.wizard.exec()
        self.wizard.deleteLater()
        self.wizard = None

    def toggle_monitor(self):
        if self.serial is not None:
            self.stop_monitor()
            self.status.setText("Monitor stopped. USB port released.")
            return
        port = self.port.currentText().strip()
        problem = check_access(port) if port else "Select a USB port first."
        if problem:
            self.status.setText(problem)
            return
        try:
            self.serial = serial.Serial(port, 115200, timeout=0, write_timeout=1)
        except (OSError, ValueError) as error:
            self.status.setText(f"Cannot open {port}. Close other serial monitors. {error}")
            return
        self.partial = ""
        self.reset_indicators()
        self.log.setMaximumBlockCount(2000)
        self.log.appendPlainText(f"--- {port} · 115200 baud ---")
        self.monitor.setText("Stop serial monitor")
        self.port.setEnabled(False)
        self.status.setText("Listening. Press EN on the ESP32 to see startup and the first measurement.")
        self.poll.start()

    def read_serial(self):
        try:
            data = self.serial.read(4096)
        except OSError as error:
            self.stop_monitor()
            self.status.setText(f"Serial monitor disconnected. {error}")
            return
        if data:
            self.log.moveCursor(QTextCursor.MoveOperation.End)
            lines = (self.partial + data.decode(errors="replace")).split("\n")
            self.partial = lines.pop()[-512:]
            for line in lines:
                line = line.rstrip("\r")
                if "SET1 " in line or "CFG1 " in line:
                    continue
                self.log.insertPlainText(line + "\n")
                self.handle_line(line)

    def stop_monitor(self):
        self.poll.stop()
        if self.serial is not None:
            self.serial.close()
            self.serial = None
        self.log.setMaximumBlockCount(0)
        self.port.setEnabled(True)
        self.monitor.setText("Start serial monitor · 115200 baud")

    def copy_decoder(self):
        try:
            source = (self.project / "payloads/mcp9808-v1/decode.js").read_text(encoding="utf-8")
        except OSError as error:
            self.status.setText(str(error))
            return
        QApplication.clipboard().setText(source)
        self.status.setText("Copied MCP9808 v1 codec. Use a separate device profile for fPort 2.")

    def start_build(self):
        self.run_platformio()

    def confirm_upload(self):
        port = self.port.currentText().strip()
        if not port or port.startswith("-"):
            self.status.setText("Select a USB port first.")
            return
        problem = check_access(port)
        if problem:
            self.status.setText(problem)
            return
        answer = QMessageBox.question(
            self, "Flash ESP32", f"Replace the firmware on {port} with the MCP9808 bench build?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.run_platformio(port)

    def run_platformio(self, port=None):
        self.stop_monitor()
        args = ["-m", "platformio", "run", "-d", "firmware", "-e", "mcp9808_bench"]
        self.upload_port = port
        if port:
            args.extend(["-t", "upload", "--upload-port", port])
        self.log.clear()
        self.status.setText("Running PlatformIO…")
        self.set_busy(True)
        self.process.start(sys.executable, args)

    def set_busy(self, busy):
        for widget in (self.build, self.upload, self.port, self.monitor, self.provision, self.ota):
            widget.setEnabled(not busy)

    def read_log(self):
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(bytes(self.process.readAllStandardOutput()).decode(errors="replace"))

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.set_busy(False)
            self.status.setText(self.process.errorString())

    def done_build(self, code, status):
        self.read_log()
        self.set_busy(False)
        if code or status != QProcess.ExitStatus.NormalExit or not self.binary.is_file():
            self.status.setText(upload_error(self.upload_port, self.log.toPlainText()))
        elif self.upload_port:
            self.status.setText("Uploaded. Click Start serial monitor and press EN on the ESP32.")
        else:
            self.status.setText(str(self.binary))

    def reject(self):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self.stop_monitor()
            super().reject()

    def closeEvent(self, event: QCloseEvent):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            event.ignore()
        else:
            super().closeEvent(event)
