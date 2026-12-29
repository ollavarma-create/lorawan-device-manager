"""Serial port selection and Linux upload diagnostics."""

import os
import re
import stat
import sys


def port_choices(ports):
    return sorted(p.device for p in ports if not re.fullmatch(r"/dev/ttyS[0-9]+", p.device))


def permission_help(port):
    import grp

    message = f"Permission denied. Cannot open {port} for reading and writing. "
    try:
        gid = os.stat(port).st_gid
        group = grp.getgrgid(gid).gr_name
    except (OSError, KeyError):
        return message + "Reconnect the board and check the port permissions."
    message += f"Port group: {group}. "
    if group in ("dialout", "uucp") and gid not in {*os.getgroups(), os.getegid()}:
        return (message + "If you are not already a member, run in a terminal:\n"
                f'sudo usermod -aG {group} "$USER"\n'
                "Log out of the desktop completely, log back in and retry the upload.")
    return message + "Check the device permissions and USB serial udev rules."


def check_access(port):
    if not sys.platform.startswith("linux") or not port.startswith("/dev/"):
        return None
    try:
        mode = os.stat(port).st_mode
    except FileNotFoundError:
        return f"{port} was not found. Reconnect the board and select the current port."
    except PermissionError:
        return permission_help(port)
    except OSError:
        return None
    if stat.S_ISCHR(mode) and not os.access(port, os.R_OK | os.W_OK):
        return permission_help(port)
    return None


def upload_error(port, log):
    if port and sys.platform.startswith("linux"):
        for line in log.splitlines():
            if port in line and ("[Errno 13]" in line or "permission denied" in line.lower()):
                return permission_help(port)
    return "PlatformIO failed. Check the log."
