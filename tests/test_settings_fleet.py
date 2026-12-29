import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from keyring.errors import KeyringError
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QScrollArea, QTabWidget

from lorawan_manager.gui import BenchWindow
from lorawan_manager.inventory import plan_status
from lorawan_manager.settings import OTA_SERVICE


class SettingsFleetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.ini = Path(directory.name) / "settings.ini"
        prefs = QSettings(str(self.ini), QSettings.Format.IniFormat)
        for obj in [patch("lorawan_manager.settings.QSettings", return_value=prefs),
                    patch("lorawan_manager.fleet.QStandardPaths.writableLocation", return_value=directory.name)]:
            obj.start()
            self.addCleanup(obj.stop)
        self.store = {}
        keyring = patch("lorawan_manager.settings.keyring")
        self.keys = keyring.start()
        self.addCleanup(keyring.stop)
        self.keys.get_password.side_effect = lambda service, name: self.store.get((service, name))
        self.keys.set_password.side_effect = lambda service, name, value: self.store.update({(service, name): value})
        self.keys.delete_password.side_effect = lambda service, name: self.store.pop((service, name))

    def window(self):
        w = BenchWindow(Path(__file__).resolve().parents[1])
        self.addCleanup(w.fleet.store.db.close)
        self.addCleanup(w.close)
        return w

    def test_drain_tools_are_separate_from_connections(self):
        w = self.window()
        fleet, settings = w.fleet, w.settings
        for sensor, encoding in [("switch", "drain-v1"), ("mcp9808", "mcp9808-v1")]:
            fleet.store.save(dict(name=sensor, board="devkit", power="Normal", sensor=sensor,
                                  encoding=encoding, seconds=60))
        fleet.reload()
        plans = fleet.tree.topLevelItem(0)
        fleet.tree.setCurrentItem(plans.child(0))
        self.assertFalse(fleet.drain.isHidden())
        fleet.drain.click()
        self.assertTrue(settings.create_button.isVisible())
        self.assertTrue(settings.queue_button.isVisible())
        self.assertFalse(settings.token.isVisible())
        settings.close()
        fleet.tree.setCurrentItem(plans.child(1))
        self.assertTrue(fleet.drain.isHidden())
        self.assertFalse(fleet.temperature.isHidden())
        settings.open_connections()
        self.assertTrue(settings.token.isVisible())
        self.assertTrue(settings.ssid.isVisible())
        self.assertTrue(settings.refresh.isVisible())
        for control in (settings.profile, settings.create_button, settings.check_button, settings.queue_button):
            self.assertFalse(control.isVisible())
        settings.close()

    def test_settings_width(self):
        settings = self.window().settings
        settings.connections.addItem("long-host." * 12 + " | tenant UUID | TLS")
        settings.open_connections()
        self.app.processEvents()
        scroll = settings.findChild(QScrollArea)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)
        settings.close()

    def test_ssid_validation(self):
        window = self.window()
        s = window.settings
        s.ssid.setText("wrong\tname")
        s.wifi_password.setText("password")
        s.save_wifi()
        self.assertNotIn((OTA_SERVICE, "default"), self.store)
        self.assertIn("U+0009", s.wifi_status.text())
        s.ssid.setText("\nLabä\r")
        self.assertIn("5/32", s.ssid_hint.text())
        s.wifi_password.setText(" password! ")
        s.save_wifi()
        self.assertEqual(s.ssid.text(), "Labä")
        self.assertEqual(s.preferences.value("ssid"), "Labä")
        self.assertEqual(s.wifi_password.text(), " password! ")
        window.close()

    def test_passwords(self):
        first = self.window()
        self.assertFalse(first.findChildren(QTabWidget))
        s = first.settings
        s.ssid.setText("test")
        s.wifi_password.setText("wifi-example")
        s.ota_password.setText("ota-example")
        s.save_wifi()
        s.preferences.sync()
        self.assertNotIn("wifi-example", self.ini.read_text())
        self.assertNotIn("ota-example", self.ini.read_text())
        first.close()
        other = self.window().settings
        self.assertEqual(other.wifi_password.text(), "wifi-example")
        self.assertEqual(other.ota_password.text(), "ota-example")
        other.ssid.setText("different")
        self.assertFalse(other.wifi_password.text())
        other.forget_wifi()
        self.assertNotIn((OTA_SERVICE, "default"), self.store)
        other.ssid.setText("test")
        self.assertFalse(other.ota_password.text())
        self.keys.set_password.side_effect = KeyringError()
        other.wifi_password.setText("private")
        other.save_wifi()
        self.assertIn("Could not save", other.wifi_status.text())

    def test_legacy_and_persistent_status(self):
        scope = "plain|host|tenant"
        plan = dict(scope=scope, application="app", profile="profile", name="Bench", board="devkit",
                    power="Normal", sensor="mcp9808")
        item = dict(tagged=True, name="Bench", profile_id="profile", profile="MCP",
                    seen="2026-01-01", eui="020000fffe000001")
        snapshot = dict(updated="now", applications=[["Test", "app"]], devices={"app": [item]})
        fleet = self.window().fleet
        identifier = fleet.store.save(plan)
        fleet.update_server(scope, snapshot)
        self.assertEqual(fleet.tree.topLevelItem(0).child(0).text(3), "Provisioned*")
        self.assertEqual(plan_status(dict(plan, dev_eui=""), {scope: snapshot}), "Draft")
        snapshot["devices"]["app"].append(item)
        self.assertEqual(plan_status(plan, {scope: snapshot}), "Draft")
        plan.update(dev_eui=item["eui"], provisioned=False)
        self.assertEqual(plan_status(plan, {}), "Registered")
        plan.update(provisioned=True)
        fleet.store.save(plan, identifier)
        self.assertEqual(self.window().fleet.tree.topLevelItem(0).child(0).text(3), "Provisioned")
