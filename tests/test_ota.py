import os
import socket
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication, QLineEdit, QPushButton

from lorawan_manager.inventory import catalog, pin_defaults
from lorawan_manager.ota import CredentialReview, OtaDialog, config_packet, wifi_failure
from lorawan_manager.ota_upload import check_host, verify_boot, verify_target
from lorawan_manager.temperature import TemperatureBench


class OtaTests(unittest.TestCase):
    eui = "020000fffe000001"

    def test_wifi_failure_stages(self):
        for reason, hint in [(201, "SSID"), (202, "authentication"), (204, "handshake"),
                             (203, "Association"), (200, "Beacon"), (0, "No Wi-Fi link")]:
            self.assertIn(hint, wifi_failure(f"[WiFi] LINK_FAILED {reason}"))
        self.assertIn("DHCP", wifi_failure("[WiFi] DHCP_TIMEOUT"))
        self.assertEqual("", wifi_failure("[WiFi] Target found: channel=6"))

    def test_pasted_ssid(self):
        packet = config_packet(self.eui, "\n Lab ä \r\n", " secret! ", " ota-pass ")
        self.assertEqual([bytes.fromhex(x.decode()).decode() for x in packet.split()[2:]],
                         [" Lab ä ", " secret! ", " ota-pass "])
        for bad in ("aa\nb", "\r\n", "a\tb", "a\u200bb", "a\u2028b", "a\x00b"):
            with self.assertRaises(ValueError):
                config_packet(self.eui, bad, "password", "password")

    @patch("lorawan_manager.ota_upload.verify_target")
    @patch("builtins.print")
    def test_host_pending_is_not_an_upload_error(self, log, verify):
        for error, code in [(socket.gaierror(-2, "Unknown"), 4), (TimeoutError(), 5),
                            (ConnectionRefusedError(), 5)]:
            verify.side_effect = error
            self.assertEqual(check_host("bench.local", self.eui), code)
        log.assert_not_called()
        verify.side_effect = ValueError("Wrong device")
        self.assertEqual(check_host("bench.local", self.eui), 1)
        self.assertIn("Wrong device", log.call_args.args[0])

    def test_packet(self):
        data = config_packet(self.eui, "ä" * 16, "a" * 63, "b" * 63)
        self.assertLess(len(data), 384)
        self.assertEqual(bytes.fromhex(data.split()[2].decode()).decode(), "ä" * 16)
        with self.assertRaises(ValueError):
            config_packet(self.eui, "ä" * 17, "a" * 8, "b" * 8)
        with self.assertRaises(ValueError):
            config_packet(self.eui, "ssid", "abcde12345", "")

    @patch("lorawan_manager.ota_upload.socket.socket")
    def test_wrong_upload_target(self, socket):
        probe = socket.return_value.__enter__.return_value
        probe.recv.return_value = b"MCP9808-OTA1 020000fffe000002"
        with self.assertRaises(ValueError):
            verify_target("192.0.2.1", self.eui)
        probe.recv.return_value = f"MCP9808-OTA1 {self.eui}".encode()
        self.assertEqual(verify_target("192.0.2.1", self.eui), "192.0.2.1")
        probe.send.assert_called_with(b"MCP9808-OTA1?")

    @patch("lorawan_manager.ota_upload.socket.socket")
    def test_boot_confirmation(self, socket):
        probe = socket.return_value.__enter__.return_value
        address = "192.0.2.1"
        sender = (address, 3234)
        response = f"MCP9808-BOOT1 {self.eui} current".encode()
        probe.recvfrom.side_effect = [(response, ("192.0.2.2", 3234)),
                                      (f"MCP9808-BOOT1 {self.eui} old".encode(), sender),
                                      (response, sender)]
        self.assertTrue(verify_boot(address, self.eui, "current"))
        self.assertEqual(probe.sendto.call_count, 3)
        with patch("lorawan_manager.ota_upload.time.monotonic", side_effect=[0, 50]):
            self.assertFalse(verify_boot(address, self.eui, "current"))

    @patch("lorawan_manager.ota_upload.socket.socket")
    def test_boot_retry_and_diagnostics(self, socket):
        probe = socket.return_value.__enter__.return_value
        address = "192.0.2.1"
        sender = (address, 3234)
        response = f"MCP9808-BOOT1 {self.eui} current".encode()
        probe.recvfrom.side_effect = [TimeoutError(), (response, sender)]
        self.assertTrue(verify_boot(address, self.eui, "current"))
        self.assertEqual(probe.sendto.call_count, 2)
        for reply, hint in [(TimeoutError(), "No boot reply"),
                            ((response + b"x", sender), "checksum"),
                            ((b"MCP9808-BOOT1 different current", sender), "different DevEUI")]:
            probe.recvfrom.side_effect = [reply]
            with patch("lorawan_manager.ota_upload.time.monotonic", side_effect=[0, 1, 50]), patch("builtins.print") as log:
                self.assertFalse(verify_boot(address, self.eui, "current"))
                self.assertIn(hint, log.call_args.args[0])

    def test_configure_and_open(self):
        app = QApplication.instance() or QApplication([])
        project = Path(__file__).resolve().parents[1]
        plan = dict(name="Test", board="devkit", sensor="mcp9808", power="Normal", dev_eui=self.eui,
                    encoding="mcp9808-v1", seconds=60, pins=pin_defaults(catalog(project), "devkit", "mcp9808"))
        settings = SimpleNamespace(ssid=QLineEdit("Test network"), wifi_password=QLineEdit("wifi-test"),
                                   ota_password=QLineEdit("ota-test"))
        save = Mock()
        bench = TemperatureBench(None, project, plan, settings=settings, save=save)
        bench.serial = Mock()
        bench.serial.write.side_effect = len
        dialog = OtaDialog(bench)
        bench.ota_dialog = dialog
        dialog.configure.click()
        bench.serial.write.assert_called_once_with(b"OTAINFO1\n")
        bench.handle_line("[OTA1] BOARD 020000fffe000002 EMPTY")
        self.assertEqual(bench.serial.write.call_count, 1)
        dialog.configure.click()
        with patch.object(CredentialReview, "exec", return_value=0):
            bench.handle_line(f"[OTA1] BOARD {self.eui} EMPTY")
        self.assertEqual(bench.serial.write.call_count, 2)
        dialog.configure.click()

        def review(window):
            wifi, ota = window.findChildren(QPushButton)[:2]
            masked, visible = QLineEdit.EchoMode.Password, QLineEdit.EchoMode.Normal
            self.assertEqual(window.wifi.echoMode(), masked)
            self.assertEqual(window.ota.echoMode(), masked)
            for button, field, other in [(wifi, window.wifi, window.ota), (ota, window.ota, window.wifi)]:
                button.pressed.emit()
                self.assertEqual(field.echoMode(), visible)
                self.assertEqual(other.echoMode(), masked)
                button.released.emit()
                self.assertEqual(field.echoMode(), masked)
            window.ssid.setText("ab\tcd")
            window.accept()
            self.assertFalse(window.result())
            self.assertIn("U+0009", window.warning.text())
            window.ssid.setText("\nTest network")
            self.assertIn("12/32", window.ssid_hint.text())
            window.wifi.setText("bad")
            window.accept()
            self.assertFalse(window.result())
            window.wifi.setText("corrected ")
            self.assertIn("Wi-Fi password", window.warning.text())
            window.ota.setText("corrected-ota")
            window.accept()
            return window.result()

        with patch.object(CredentialReview, "exec", review):
            bench.handle_line(f"[OTA1] BOARD {self.eui} EMPTY")
        self.assertEqual(bench.serial.write.call_args.args[0],
                         config_packet(self.eui, "Test network", "corrected ", "corrected-ota"))
        self.assertEqual(settings.ota_password.text(), "corrected-ota")
        self.assertNotIn("corrected", dialog.log.toPlainText())
        save.assert_not_called()
        bench.handle_line(f"[OTA1] SAVED {self.eui}")
        save.assert_called_once()
        self.assertEqual(plan["ota_eui"], self.eui)
        self.assertNotIn("wifi-test", str(plan))
        dialog.local.click()
        bench.serial.write.assert_called_with(f"RUN1 {self.eui} 05\n".encode())
        bench.handle_line("[OTA1] READY 192.0.2.1 5")
        self.assertEqual(dialog.host.text(), "192.0.2.1")
        self.assertTrue(dialog.upload.isEnabled())
        bench.handle_line("[OTA1] Connecting")
        bench.handle_line("[OTA1] Wi-Fi connection failed")
        bench.handle_line("[OTA1] Closed")
        self.assertIn("DHCP", dialog.status.text())
        for stage, hint in [("LINK_FAILED 201", "SSID"), ("DHCP_TIMEOUT", "DHCP leases")]:
            dialog.local.click()
            bench.handle_line("[OTA1] Connecting")
            bench.handle_line("[WiFi] STA MAC 02:00:00:00:00:01")
            self.assertEqual(dialog.pending, "start")
            self.assertTrue(dialog.timer.isActive())
            bench.handle_line(f"[WiFi] {stage}")
            bench.handle_line("[OTA1] Wi-Fi connection failed")
            bench.handle_line("[OTA1] Closed")
            self.assertIn(hint, dialog.status.text())
            self.assertIn(stage, dialog.log.toPlainText())
            self.assertTrue(dialog.local.isEnabled())
        dialog.debug.setChecked(True)
        dialog.local.click()
        bench.serial.write.assert_called_with(f"RUN1 {self.eui} 05 DEBUG\n".encode())
        bench.handle_line("[OTA1] REJECTED")
        self.assertIn("Debug request rejected", dialog.status.text())
        dialog.close()
        bench.close()

    def test_remote_ota_without_usb(self):
        app = QApplication.instance() or QApplication([])
        project = Path(__file__).resolve().parents[1]
        scope = "plain|example.test:8080|tenant"
        plan = dict(name="Test", board="devkit", sensor="mcp9808", power="Normal", dev_eui=self.eui,
                    ota_eui=self.eui, scope=scope, application="app", profile="profile",
                    encoding="mcp9808-v1", seconds=60, pins=pin_defaults(catalog(project), "devkit", "mcp9808"))
        settings = Mock(connected=True)
        settings.credential_scope.return_value = scope
        settings.address.text.return_value = "example.test:8080"
        settings.token.text.return_value = "test-token"
        settings.tls.isChecked.return_value = False
        bench = TemperatureBench(None, project, plan, settings=settings)
        self.assertIsNone(bench.serial)
        dialog = OtaDialog(bench)
        with patch.object(dialog, "confirm", return_value=True), patch.object(dialog, "launch") as launch:
            dialog.remote.click()
            state, module, request = launch.call_args.args
            self.assertEqual((state, module, request["operation"]), ("queue", "chirpstack", "bench_ota"))
            self.assertEqual((request["minutes"], request["eui"]), (5, self.eui))
            self.assertFalse({"wifi", "password", "ssid"}.intersection(request))
        with patch.object(dialog, "launch") as launch:
            dialog.probe.click()
            launch.assert_called_once_with("probe", "ota_upload",
                                           dict(host=dialog.host.text(), eui=self.eui, check_only=True))
        for code in (4, 5):
            with patch.object(dialog.process, "readAllStandardOutput", return_value=b""):
                dialog.busy("probe")
                dialog.finished_job(code, QProcess.ExitStatus.NormalExit)
                self.assertIn("yet", dialog.status.text())
                self.assertTrue(dialog.probe.isEnabled())
                self.assertEqual(dialog.log.toPlainText(), "")
        with patch.object(dialog.process, "readAllStandardOutput", return_value=b"192.0.2.77\n"):
            dialog.busy("probe")
            dialog.finished_job(0, QProcess.ExitStatus.NormalExit)
            self.assertEqual(dialog.host.text(), "192.0.2.77")
            self.assertTrue(dialog.verified.isHidden())
        for code in (0, 3, 1):
            dialog.busy("upload")
            self.assertTrue(dialog.verified.isHidden())
            with patch.object(dialog.process, "readAllStandardOutput", return_value=b""):
                dialog.finished_job(code, QProcess.ExitStatus.NormalExit)
            self.assertEqual(dialog.verified.isHidden(), code != 0)
            if code == 0:
                dialog.receive("[OTA1] Closed")
                self.assertIn("verified", dialog.status.text())
        dialog.close()
        bench.close()
