from pathlib import Path
import sys

from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from .settings import SettingsDialog
from .fleet import Fleet


class BenchWindow(QWidget):
    def __init__(self, project: Path):
        super().__init__()
        self.project = project
        self.setWindowTitle("LoRaWAN Device Manager")
        self.resize(940, 560)
        self.settings = SettingsDialog(self)
        self.fleet = Fleet(project, self.settings)
        QVBoxLayout(self).addWidget(self.fleet)

    def closeEvent(self, event: QCloseEvent):
        if self.settings.busy:
            self.fleet.tip.setText("Wait for the current operation to finish before closing.")
            event.ignore()
            return
        self.settings.save_preferences()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("LoRaWAN Device Manager")
    window = BenchWindow(Path.cwd())
    window.show()
    return app.exec()
