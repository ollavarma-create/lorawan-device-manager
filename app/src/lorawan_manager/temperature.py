"""Build and upload a saved MCP9808 bench plan."""

from pathlib import Path
import sys

import serial
from PySide6.QtCore import QTimer, QProcess, QProcessEnvironment, Qt
from PySide6.QtGui import QCloseEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QLabel, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout,
)
from serial.tools import list_ports

from .inventory import validate_pins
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
    def __init__(self, parent, project: Path, plan, choose_target=None):
        super().__init__(parent)
        self.setWindowTitle(f"MCP9808 bench · {plan['name']}")
        self.resize(690, 480)
        self.project = project
        self.binary = project / "firmware/.pio/build/mcp9808_bench/firmware.bin"
        layout = QVBoxLayout(self)
        pins = " · ".join(f"{key} {pin}" for key, pin in plan["pins"].items())
        wiring = QLabel(f"3.3 V · common GND · MCP9808 at 0x18 · {plan['seconds']} s\n{pins}")
        wiring.setWordWrap(True)
        layout.addWidget(wiring)
        note = QLabel("Connect the 868 MHz antenna before powering the radio. "
                      "Without a local AppKey, read temperatures over USB at 115200 baud.")
        note.setWordWrap(True)
        layout.addWidget(note)
        if choose_target:
            target = QPushButton("ChirpStack application and profile…")
            target.setToolTip("Select the target for this local plan. Registration is manual.")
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
            self.serial = serial.Serial(port, 115200, timeout=0)
        except (OSError, ValueError) as error:
            self.status.setText(f"Cannot open {port}. Close other serial monitors. {error}")
            return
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
            self.log.insertPlainText(data.decode(errors="replace"))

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
        for widget in (self.build, self.upload, self.port, self.monitor):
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
