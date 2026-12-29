import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PySide6.QtWidgets import QApplication, QComboBox
    from lorawan_manager.editor import DeviceEditor, TargetDialog
    from lorawan_manager.fleet import Fleet
    from lorawan_manager.inventory import catalog, pin_defaults
    from lorawan_manager.temperature import TemperatureBench
except ModuleNotFoundError as error:
    if error.name not in ("PySide6", "serial"):
        raise
    raise unittest.SkipTest("Install the GUI dependencies to test the bench") from error


class BenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.project = Path(__file__).resolve().parents[1]
        cls.data = catalog(cls.project)
        cls.plan = dict(name="Test", board="devkit", sensor="mcp9808", power="Normal",
                        encoding="mcp9808-v1", seconds=60, template="temperature",
                        pins=pin_defaults(cls.data, "devkit", "mcp9808"),
                        scope="", application="", profile="")

    def test_connection_catalog_without_inventory(self):
        settings = SimpleNamespace(connected=True, credential_scope=lambda: "plain|host|tenant",
                                   application=QComboBox(), profile=QComboBox())
        settings.application.addItem("Select…", None)
        settings.application.addItem("Bench", "a")
        settings.profile.addItem("MCP", "p")
        fleet = SimpleNamespace(settings=settings, store=SimpleNamespace(servers=dict))
        servers = Fleet.target_servers(fleet)
        for dialog in (TargetDialog(None, servers, self.plan),
                       DeviceEditor(None, self.data, servers, self.plan)):
            dialog.server.setCurrentIndex(1)
            self.assertEqual(dialog.application.itemData(1), "a")
            self.assertEqual(dialog.profile.itemData(1), "p")
            dialog.server.setCurrentIndex(0)
            self.assertEqual(dialog.application.count(), 1)
            dialog.close()

    @unittest.skipUnless(hasattr(os, "openpty"), "Needs a pseudo terminal")
    def test_monitor(self):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        bench = TemperatureBench(None, self.project, self.plan)
        bench.show()
        bench.port.setEditText(os.ttyname(slave))
        bench.monitor.click()
        port = bench.serial
        self.assertEqual(port.baudrate, 115200)
        os.write(master, b"[MCP9808] 25.0625 C\r\n")
        bench.read_serial()
        self.assertIn("25.0625 C", bench.log.toPlainText())
        with patch.object(bench.process, "start"):
            bench.run_platformio(port.port)
            self.assertFalse(port.is_open)
        bench.set_busy(False)
        bench.monitor.click()
        port = bench.serial
        bench.close()
        self.assertFalse(port.is_open)
        self.assertFalse(bench.poll.isActive())
