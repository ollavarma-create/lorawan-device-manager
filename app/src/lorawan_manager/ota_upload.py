"""Build the selected plan and run the installed ESP32 Arduino uploader in a child process."""

import hashlib
import importlib.util
import ipaddress
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

from platformio.project.config import ProjectConfig


def verify_target(host, eui):
    if not re.fullmatch("[0-9a-f]{16}", eui):
        raise ValueError("Invalid DevEUI.")
    address = socket.gethostbyname(host)
    ip = ipaddress.IPv4Address(address)
    if ip.is_multicast or ip.is_unspecified or ip.is_loopback or address == "255.255.255.255":
        raise ValueError("Enter the ESP32 address on your local network.")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.settimeout(1.5)
        probe.connect((address, 3234))
        for _ in range(3):
            probe.send(b"MCP9808-OTA1?")
            try:
                reply = probe.recv(128)
            except TimeoutError:
                continue
            if reply != f"MCP9808-OTA1 {eui}".encode():
                raise ValueError("Wrong device or firmware. Upload cancelled.")
            return address
    raise ValueError("No matching OTA response. Check the IP address and maintenance window.")


def verify_boot(address, eui, digest):
    expected = f"MCP9808-BOOT1 {eui} {digest}".encode()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.settimeout(0.8)
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                probe.sendto(b"MCP9808-BOOT1?", (address, 3234))
                reply, sender = probe.recvfrom(128)
                if sender == (address, 3234) and reply == expected:
                    return True
            except OSError:
                time.sleep(0.2)
    return False


def upload(host, eui, password):
    if not password:
        raise ValueError("Enter the OTA password in ChirpStack connections.")
    config = ProjectConfig.get_instance("firmware/platformio.ini")
    packages = Path(config.get("platformio", "packages_dir"))
    binary = Path("firmware/.pio/build/mcp9808_bench/firmware.bin").resolve()
    print("Building MCP9808 firmware…", flush=True)
    subprocess.run([sys.executable, "-m", "platformio", "run", "-d", "firmware", "-e", "mcp9808_bench"],
                   stdin=subprocess.DEVNULL, check=True)
    if not binary.is_file():
        raise ValueError("Build did not produce firmware.bin.")
    if not 0 < binary.stat().st_size <= 0x1E0000:
        raise ValueError("Invalid image size for min_spiffs OTA partition.")
    # Compare against ESP.getSketchMD5 for build identification only.
    digest = hashlib.md5(binary.read_bytes(), usedforsecurity=False).hexdigest()
    address = verify_target(host, eui)
    print(f"Matched {eui} at {address}. Uploading…", flush=True)
    script = packages / "framework-arduinoespressif32/tools/espota.py"
    spec = importlib.util.spec_from_file_location("espota", script)
    uploader = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(uploader)
    uploader.TIMEOUT = 3
    result = uploader.serve(address, "0.0.0.0", 3232, 3233, password, str(binary))
    if result != 0:
        return 1
    print("Transfer complete. Checking the running firmware…", flush=True)
    return 0 if verify_boot(address, eui, digest) else 3


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        if request.pop("check_only", False):
            print(verify_target(**request))
        else:
            sys.exit(upload(**request))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"OTA failed: {error}", file=sys.stderr)
        sys.exit(1)
