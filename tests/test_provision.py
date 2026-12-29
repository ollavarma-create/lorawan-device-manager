"""Exercise the real GUI, subprocess, gRPC stubs and USB protocol without a network server or board."""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import grpc
from chirpstack_api import api
from google.protobuf.empty_pb2 import Empty
from PySide6.QtWidgets import QApplication, QComboBox, QMessageBox

from lorawan_manager.commission import matches, profile_template
from lorawan_manager.chirpstack import run
from lorawan_manager.inventory import catalog, pin_defaults
from lorawan_manager.provision import ProvisionDialog
from lorawan_manager.temperature import TemperatureBench


class Apps(api.ApplicationServiceServicer):
    def Get(self, request, context):
        return api.GetApplicationResponse(application=api.Application(id="old", name="Old", tenant_id="tenant"))

    def List(self, request, context):
        return api.ListApplicationsResponse(total_count=1, result=[api.ApplicationListItem(id="old", name="Old")])

    def Create(self, request, context):
        return api.CreateApplicationResponse(id="app")


class Profiles(api.DeviceProfileServiceServicer):
    def Get(self, request, context):
        return api.GetDeviceProfileResponse(device_profile=profile_template("tenant", 60))

    def List(self, request, context):
        return api.ListDeviceProfilesResponse()

    def Create(self, request, context):
        self.profile = request.device_profile
        return api.CreateDeviceProfileResponse(id="profile")


class Devices(api.DeviceServiceServicer):
    device = None
    keys = None
    fail_keys = False

    def List(self, request, context):
        result = api.ListDevicesResponse()
        if self.device:
            result.result.add(dev_eui=self.device.dev_eui)
            result.total_count = 1
        return result

    def Create(self, request, context):
        self.device = request.device
        return Empty()

    def Get(self, request, context):
        return api.GetDeviceResponse(device=self.device)

    def Enqueue(self, request, context):
        self.queued = request.queue_item
        return api.EnqueueDeviceQueueItemResponse(id="queued")

    def CreateKeys(self, request, context):
        if self.fail_keys:
            context.abort(grpc.StatusCode.PERMISSION_DENIED, "test")
        self.keys = request.device_keys
        return Empty()

    def GetMetrics(self, request, context):
        result = api.GetDeviceMetricsResponse()
        result.states["bench_sample"].value = self.device.variables["bench_id"] + ":0"
        return result


class ProvisionTests(unittest.TestCase):
    def setUp(self):
        self.server = grpc.server(ThreadPoolExecutor(max_workers=2))
        self.devices, self.profiles = Devices(), Profiles()
        api.add_ApplicationServiceServicer_to_server(Apps(), self.server)
        api.add_DeviceProfileServiceServicer_to_server(self.profiles, self.server)
        api.add_DeviceServiceServicer_to_server(self.devices, self.server)
        self.address = "127.0.0.1:" + str(self.server.add_insecure_port("127.0.0.1:0"))
        self.server.start()
        self.addCleanup(self.server.stop, 0)
        self.eui = "020000fffe000001"
        self.options = dict(eui=self.eui, application="", new_app="New", profile="", seconds=60,
                            name="Bench", join="0200000000000001")

    def rpc(self, operation, **options):
        return run(self.address, "tenant", "test", False, operation, **options)

    def test_partial_failure_and_duplicate(self):
        preview = self.rpc("bench_check", **self.options)
        self.assertIsNone(self.devices.device)
        self.devices.fail_keys = True
        result = self.rpc("bench_create", preview=preview, **self.options)
        self.assertIn("USB has not been written", result["message"])
        self.assertNotIn("key", result)
        self.assertIn("already registered", self.rpc("bench_check", **self.options)["message"])
        self.assertEqual(self.rpc("bench_sample", eui=self.eui, bench_id="old"), {"waiting": True})

    def test_existing_targets_and_changed_preview(self):
        opts = dict(self.options, application="old", profile="existing")
        preview = self.rpc("bench_check", **opts)
        with self.assertRaises(ValueError):
            self.rpc("bench_create", preview=dict(preview, app_name="Renamed"), **opts)
        self.assertIsNone(self.devices.device)
        result = self.rpc("bench_create", preview=preview, **opts)
        self.assertEqual(result["application"], "old")
        self.assertEqual(result["profile"], "existing")
        self.assertEqual(self.devices.device.join_eui, opts["join"])
        self.assertFalse(hasattr(self.profiles, "profile"))

    def test_ota_downlink(self):
        opts = dict(self.options, application="old", profile="existing")
        self.rpc("bench_create", preview=self.rpc("bench_check", **opts), **opts)
        for changes in (dict(minutes=16), dict(application="different"), dict(seconds=90)):
            with self.assertRaises(ValueError):
                self.rpc("bench_ota", **dict(dict(opts, minutes=5), **changes))
        self.assertFalse(hasattr(self.devices, "queued"))
        self.assertEqual(self.rpc("bench_ota", minutes=5, **opts)["queue_id"], "queued")
        self.assertEqual(self.devices.queued.f_port, 1)
        self.assertEqual(self.devices.queued.data, bytes((2, 5)))

    def test_mismatch(self):
        expected = profile_template("tenant", 60)
        actual = profile_template("tenant", 60)
        self.assertTrue(matches(actual, expected))
        actual.payload_codec_script = "other"
        self.assertFalse(matches(actual, expected))
        self.assertFalse(matches(profile_template("tenant", 120), expected))

    @unittest.skipUnless(hasattr(os, "openpty"), "Needs a pseudo terminal")
    def test_usb_to_decoded_zero(self):
        app = QApplication.instance() or QApplication([])
        project = Path(__file__).resolve().parents[1]
        plan = dict(name="Test", board="devkit", sensor="mcp9808", power="Normal",
                    encoding="mcp9808-v1", seconds=60, pins=pin_defaults(catalog(project), "devkit", "mcp9808"))
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        os.set_blocking(master, False)
        bench = TemperatureBench(None, project, plan)
        self.addCleanup(bench.close)
        bench.port.setEditText(os.ttyname(slave))
        bench.monitor.click()
        settings = SimpleNamespace(credential_scope=lambda: "plain|host|tenant",
                                   address=SimpleNamespace(text=lambda: self.address),
                                   token=SimpleNamespace(text=lambda: "test"),
                                   tls=SimpleNamespace(isChecked=lambda: False),
                                   application=QComboBox(), profile=QComboBox())
        settings.profile.addItem("BME280-ULP", "unrelated")
        for i in range(220):
            settings.profile.addItem(f"Other {i}", f"id-{i}")
        plan.update(scope=settings.credential_scope(), profile="unrelated")
        save = Mock()
        dialog = ProvisionDialog(bench, plan, settings, save)
        bench.wizard = dialog
        self.assertEqual(os.read(master, 128), b"INFO1\n")
        os.write(master, f"[USB1] {self.eui} READY 60\n".encode())
        bench.read_serial()
        dialog.application.setCurrentIndex(1)
        dialog.new_app.setText("New")
        self.assertTrue(dialog.auto_profile.isChecked())
        self.assertTrue(dialog.profile.isHidden())
        dialog.auto_profile.click()
        self.assertFalse(dialog.profile.isHidden())
        self.assertEqual(dialog.profile.currentData(), "unrelated")
        with patch.object(dialog, "call") as call:
            dialog.action.click()
            self.assertEqual(call.call_args.kwargs["profile"], "unrelated")
            dialog.profile.setCurrentIndex(0)
            dialog.action.click()
            call.assert_called_once()
        dialog.profile.setCurrentIndex(1)
        dialog.auto_profile.click()
        self.assertTrue(dialog.profile.isHidden())

        def wait_for(phase):
            end = time.monotonic() + 30
            while dialog.phase != phase and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            self.assertEqual(dialog.phase, phase, dialog.status.text())

        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.No):
            dialog.action.click()
            end = time.monotonic() + 30
            while not dialog.action.isEnabled() and time.monotonic() < end:
                app.processEvents()
                time.sleep(0.01)
            self.assertIsNone(self.devices.device)
            self.assertTrue(dialog.auto_profile.isEnabled())
            self.assertTrue(dialog.auto_profile.isChecked())
            self.assertEqual(plan["profile"], "unrelated")
            self.assertIn("Cancelled", dialog.status.text())
        with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Yes):
            dialog.action.click()
            wait_for("write")
        save.assert_called_once()
        self.assertEqual(plan["dev_eui"], self.eui)
        self.assertFalse(plan["provisioned"])
        self.assertEqual(plan["profile"], "profile")
        key = self.devices.keys.nwk_key
        self.assertEqual(os.read(master, 128).decode(), f"SET1 {self.eui} {dialog.join.text()} {key}\n")
        self.assertNotIn(key, str(plan))
        self.assertNotIn(key, bench.log.toPlainText())
        dialog.timeout()
        dialog.advance()
        self.assertEqual(os.read(master, 128), b"INFO1\n")
        dialog.receive("[USB1] 020000fffe000002 READY 60")
        with self.assertRaises(BlockingIOError):
            os.read(master, 128)
        dialog.receive(f"[USB1] {self.eui} READY 60")
        self.assertIn(key, os.read(master, 128).decode())
        os.write(master, b"[USB1] SAVED\n[OTAA] Joined\n")
        bench.read_serial()
        self.assertEqual(dialog.key, "")
        self.assertTrue(plan["provisioned"])
        self.assertEqual(save.call_count, 2)
        dialog.timer.stop()
        dialog.poll()
        wait_for("done")
        self.assertIn("0 °C", bench.indicators["ChirpStack"].text())
        dialog.reject()
