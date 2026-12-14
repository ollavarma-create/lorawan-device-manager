from pathlib import Path
import sys

from PySide6.QtCore import QProcess
from PySide6.QtGui import QCloseEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QLabel, QPlainTextEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from .cli import build_command
from .settings import SettingsDialog
from .fleet import Fleet


class BenchWindow(QWidget):
    def __init__(self, project: Path):
        super().__init__()
        self.project = project
        self.binary = project / "firmware/.pio/build/drain_bench/firmware.bin"
        self.setWindowTitle("LoRaWAN Device Manager")
        self.resize(940, 560)
        self.settings = SettingsDialog(self)
        tabs = QTabWidget()
        QVBoxLayout(self).addWidget(tabs)
        self.fleet = Fleet(project, self.settings)
        tabs.addTab(self.fleet, "Devices")
        bench = QWidget()
        tabs.addTab(bench, "Drain bench simulator")
        layout = QVBoxLayout(bench)
        layout.addWidget(QLabel("Foundation drain sensor · Bench simulation"))
        settings_button = QPushButton("Settings…")
        settings_button.clicked.connect(self.settings.open)
        layout.addWidget(settings_button)
        self.wet = QCheckBox("Switch closed (wet)")
        self.wet.setToolTip("Closing the physical bench switch connects GPIO27 to ground.")
        layout.addWidget(self.wet)
        self.payload = QLabel()
        layout.addWidget(self.payload)
        self.decoded = QLabel()
        layout.addWidget(self.decoded)
        self.build = QPushButton("Build bench firmware")
        self.build.setToolTip("Runs PlatformIO locally. The ESP32 can stay disconnected.")
        layout.addWidget(self.build)
        self.status = QLabel("Ready to build")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        layout.addWidget(self.log, 1)

        self.decoder = QProcess(self)
        self.decoder.setWorkingDirectory(str(project))
        self.decoder.finished.connect(self.show_decoded)
        self.decoder.errorOccurred.connect(self.decoder_error)
        self.wet.toggled.connect(self.preview)

        self.builder = QProcess(self)
        self.builder.setWorkingDirectory(str(project))
        self.builder.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.builder.readyReadStandardOutput.connect(self.read_log)
        self.builder.finished.connect(self.build_finished)
        self.builder.errorOccurred.connect(self.build_error)
        self.build.clicked.connect(self.start_build)
        self.preview()

    def preview(self):
        if self.decoder.state() != QProcess.ProcessState.NotRunning:
            return
        state = "01" if self.wet.isChecked() else "00"
        self.payload.setText(f"fPort 1 · {state} 32 · simulated battery 50%")
        self.decoded.setText("Decoding…")
        self.wet.setEnabled(False)
        self.decoder.start("node", ["payloads/drain-v1/preview.cjs", state])

    def decoder_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.decoded.setText("Decoder could not start. Check that Node.js is installed.")
            self.wet.setEnabled(True)

    def show_decoded(self, code, exit_status):
        output = bytes(self.decoder.readAllStandardOutput()).decode("utf-8").strip()
        self.decoded.setText(output if code == 0 and exit_status == QProcess.ExitStatus.NormalExit else "Payload decoding failed.")
        self.wet.setEnabled(True)

    def start_build(self):
        self.build.setEnabled(False)
        self.log.clear()
        self.status.setText("Building with PlatformIO…")
        executable, *arguments = build_command()
        self.builder.start(executable, arguments)

    def read_log(self):
        output = bytes(self.builder.readAllStandardOutput()).decode("utf-8", errors="replace")
        self.log.moveCursor(QTextCursor.MoveOperation.End)
        self.log.insertPlainText(output)

    def build_finished(self, code, exit_status):
        self.read_log()
        self.build.setEnabled(True)
        if code == 0 and exit_status == QProcess.ExitStatus.NormalExit and self.binary.is_file():
            self.status.setText(f"Firmware built: {self.binary}")
        else:
            self.status.setText("Build failed. See the PlatformIO log.")

    def build_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.build.setEnabled(True)
            self.status.setText(self.builder.errorString())

    def closeEvent(self, event: QCloseEvent):
        if self.settings.busy or self.builder.state() != QProcess.ProcessState.NotRunning:
            self.status.setText("Wait for the current operation to finish before closing.")
            event.ignore()
            return
        if self.decoder.state() != QProcess.ProcessState.NotRunning:
            self.decoder.blockSignals(True)
            self.decoder.kill()
            self.decoder.waitForFinished(1000)
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LoRaWAN Device Manager")
    window = BenchWindow(Path.cwd())
    window.show()
    return app.exec()
