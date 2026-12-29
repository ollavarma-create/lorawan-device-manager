import stat
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from lorawan_manager.usb_ports import check_access, port_choices, upload_error


class SerialPorts(unittest.TestCase):
    def test_hide_only_numbered_legacy_ports(self):
        keep = ["COM4", "/dev/ttyUSB0", "/dev/ttyACM0", "/dev/cu.usbserial", "/dev/ttySTM0"]
        ports = [SimpleNamespace(device=p) for p in keep + ["/dev/ttyS0", "/dev/ttyS31"]]
        self.assertEqual(port_choices(ports), sorted(keep))

    def test_unrelated_failures(self):
        for port, log in [(None, "Permission denied"), ("/dev/ttyUSB0", "Permission denied: build/"),
                          ("/dev/ttyUSB0", "could not open /dev/ttyUSB0, port busy")]:
            self.assertEqual(upload_error(port, log), "PlatformIO failed. Check the log.")

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux serial groups")
    def test_access_and_platformio_fallback(self):
        port = "/dev/ttyUSB0"
        info = SimpleNamespace(st_mode=stat.S_IFCHR, st_gid=123456)
        log = f"port is busy or doesn't exist\n[Errno 13] Permission denied: '{port}'"
        with (patch("grp.getgrgid") as group, patch("os.getgroups", return_value=[]),
              patch("os.getegid", return_value=1000), patch("os.stat", return_value=info),
              patch("os.access") as access):
            group.return_value.gr_name = "dialout"
            access.return_value = True
            self.assertIsNone(check_access(port))
            access.return_value = False
            self.assertIn('sudo usermod -aG dialout "$USER"', check_access(port))
            self.assertEqual(check_access(port), upload_error(port, log))
            with patch("os.getgroups", return_value=[123456]):
                self.assertNotIn("sudo", check_access(port))
            group.return_value.gr_name = "uucp"
            self.assertIn("-aG uucp", check_access(port))
            group.return_value.gr_name = "root"
            self.assertNotIn("sudo", check_access(port))
