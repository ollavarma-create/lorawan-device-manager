# LoRaWAN Device Manager

English · [Suomi](README.fi.md)

Provision and update ESP32 LoRaWAN devices with ChirpStack v4, USB setup, and Wi-Fi OTA. This is the initial implementation plan. The first target is a bench prototype of the foundation drain sensor.

## Device inventory and planning

Install or update the GUI from the repository root with `.venv/bin/python -m pip install -e 'app[gui]'`. Launch `.venv/bin/lorawan-manager-gui`.

- Open **Devices → ChirpStack connections…**. Set the address, tenant and TLS before entering the key. **Refresh inventory** reads the tenant's applications, profiles and devices. Repeat for each server or tenant. The tree keeps the last successful snapshot for each connection until you refresh it again.
- **Manager tag** means ChirpStack reports `managed_by=lorawan-device-manager`. **External** means this marker is absent. A marker alone cannot verify installed firmware. Hover over the device name for its DevEUI.
- **New device…** creates a local plan. Choose a starting template, board, power policy, sensor and payload. The application and profile are optional targets from the stored snapshot. **Edit…** updates the plan. **Clone…** creates an independent copy. Changing board or sensor restores suggested pins, so review custom wiring before saving.
- Try a development board first. Clone the plan and select the solar PCB to see the switched divider on GPIO34 and GPIO32. The divider is active during measurement. Validate the sleep-state voltages and actual current on your board.
- Templates come from [the YAML catalog](templates/catalog.yaml). Plans and snapshots persist in the local Qt application data directory in `devices.sqlite3`. Saving a plan leaves registered devices and firmware untouched.
- **Registered** records server registration. **Provisioned** follows USB confirmation or a verified measurement. For older devices use **Refresh inventory**. An asterisk indicates a status inferred from a single manager-tagged match by application, name and profile.

## MCP9808 temperature bench

Use a USB-powered ESP32-WROOM-32D development board, an MCP9808 breakout at address `0x18` and an RFM95W (868 MHz). Connect the antenna before powering the radio. Use 3.3 V for both modules, a common ground and I²C pull-ups to 3.3 V. Leave MCP9808 address inputs low. The radio needs a stable supply during transmission.

| Module | Signal → ESP32 GPIO |
|---|---|
| MCP9808 | SDA → 21, SCL → 22 |
| RFM95W | SCK → 18, MOSI → 23, MISO → 19, NSS → 5 |
| RFM95W | DIO0 → 4, DIO1 → 26, RESET → 14 |

1. In **Devices → New device**, choose **MCP9808 temperature bench** and enter a name. Keep the development board and Normal power. Review the pins and sample interval, then save.
2. Select the local plan, open **Build / USB…** and choose **Build MCP9808 firmware**. The resulting application image is `firmware/.pio/build/mcp9808_bench/firmware.bin`. Each build replaces the last image for that target. **Build and upload via USB…** rebuilds the selected plan and flashes the board after confirmation. Close serial monitors before uploading.
3. Click **Start serial monitor** and press EN on the ESP32. The monitor releases the port when you close the dialog or start a build. Alternatively, with the GUI monitor stopped, run `.venv/bin/pio device monitor --port /dev/ttyUSB0 --baud 115200` with your port and press EN. Check DevEUI, radio begin status 0 and temperature. A missing or invalid sensor skips the uplink. Without credentials the device logs locally. The bench stays awake and uses the selected interval, initially 60 seconds.
4. Run **ChirpStack connections → Test connection** with a tenant key that can list applications and devices, manage the new registration and read device metrics. Use **Refresh inventory** to persist a snapshot. Reopen **Build / USB…**, select the port, start the monitor and press EN. Select **Provision device…**. Check the detected DevEUI and server. Pick an existing application or enter a new name. The suggested JoinEUI is a local bench value. Use your assigned JoinEUI when applicable.
5. In **Provision device…**, leave **Find or create dedicated MCP9808 profile** checked. This ignores any saved profile for the lookup. Uncheck it to select an existing profile manually. **Check device and profile** reads the tenant inventory and checks EU868, Class A, OTAA, MAC 1.0.4, RP002-1.0.4, interval, JavaScript and measurements. Confirm the proposed changes to create the missing resources, generate the AppKey, install credentials over USB and restart. Wait for OTAA and the first decoded temperature. Refresh inventory to see the registered device.
6. The payload on fPort 2 is a signed big-endian integer in sixteenths of a degree Celsius. `01 91` gives 25.0625 °C and `FF AC` gives −5.25 °C in `temp`.

**First installation.** Upload this firmware once even if the earlier serial-only build works. It ignores `mcp9808.local.h`. Boards with old nonce state or existing credentials refuse new keys. Do not migrate an active board with legacy header credentials using this procedure. The same image works for matching wiring and interval. The local plan stores target IDs. The board stores JoinEUI and AppKey in NVS and saves join nonces. Protect physical access to USB and flash. Without TLS the API token and AppKey cross the network in clear text. Use a trusted test network or enable TLS.

**Verification and recovery.** The codec also reports `bench_sample` as a string containing a registration-specific marker and temperature. The manager checks this state through GetMetrics, including at 0 °C. If no sample arrives, check the serial log, gateway and ChirpStack events. A successful upload alone does not verify reception. For an unconfirmed USB write keep the window open and retry with the same board. After a partial server failure inspect the inventory and OTAA keys before continuing. The manager never replaces an existing registration or clears nonces.

### MCP9808 Wi-Fi OTA

1. **Upgrade an existing USB-provisioned bench once.** Select the original plan, keep the same board and pin settings and use **Build / USB… → Build and upload via USB…**. Do not erase flash or repeat OTAA provisioning. The partition table is unchanged. The firmware rejoins after a restart.
2. In **ChirpStack connections…**, enter the 2.4 GHz SSID (1–32 UTF-8 bytes), network password and a separate strong OTA password (8–63 UTF-8 bytes each). Saving to the computer is optional. Start the USB serial monitor, press EN, then open **Wi-Fi OTA… → Configure Wi-Fi and OTA via USB…**. Check the DevEUI and SSID. Press and hold **Hold to show** to reveal one password at a time. Correct the values before selecting **Write to ESP32 via USB**. Save corrections separately in connection settings to update the credential store. The board verifies the stored values by reading them back. Wi-Fi connection tests the network password and the upload tests the OTA password. Only this USB step writes passwords to the board. The local plan records the OTA DevEUI after acknowledgement. Device credentials use the separate NVS namespace `mcp-wifi`.
3. First try **Start OTA via USB**. The device prints its IP address and opens a 1–15 minute window (default 5). Measurements pause during maintenance. If the connection fails or the window expires, Wi-Fi turns off and measurements resume.
4. For a remote update, first run **Test connection** for the saved tenant. Use **Queue OTA via ChirpStack…**. The unconfirmed Class A downlink on fPort 1 contains `02 MM`, where MM is minutes (e.g. `02 05`). Delivery depends on an uplink and the queue. The timer starts when Wi-Fi connects. Avoid queuing duplicates.
5. On the same trusted LAN, select **Build and upload over Wi-Fi…** while the window is open. If `.local` fails, enter the board IP. The app builds the selected plan, checks the remote DevEUI, sends the application image and compares the running image checksum after reboot. This check helps catch mistakes. ArduinoOTA does not provide encrypted transport or signed firmware verification. Protect access to USB and flash.
6. Keep the board powered. Allow UDP 3232 and 3234 to the board and a TCP connection from the board to port 3233 on the computer. If boot confirmation times out (e.g. after an IP change), check the serial log and new ChirpStack uplinks before retrying. USB remains available for recovery.

**Network name.** Settings and USB setup show the SSID length in UTF-8 bytes. The app removes outer CR/LF characters and flags other controls and invisible formatting characters before saving. Spaces and passwords are preserved.

**Test without USB.** Keep the board powered. After queueing the command, wait for the next uplink and Wi-Fi connection. Select **Check OTA host** to query the DevEUI over the LAN without starting an upload. If name resolution fails, use the IP address from the router. Repeat the check without queueing another command. The green confirmation appears only after the running device reports the expected DevEUI and firmware digest following an upload.

**Wi-Fi troubleshooting.** Select **Wi-Fi debug for USB start** and **Start OTA via USB**. This option requires updated firmware. Leave it off when upgrading older boards. The serial log includes nearby network names and bytes. Redact these before sharing logs. `MATCH` identifies access points matching the stored SSID. `LINK_FAILED` indicates no link at timeout and `DHCP_TIMEOUT` means the board associated but received no IPv4 address.

**Linux USB permissions.** The list hides numbered `/dev/ttyS` ports. Manual entry remains available. If you see `Permission denied`, check the port group with `ls -l /dev/ttyUSB0` using your actual port. If the group is `dialout` and you are not a member, run `sudo usermod -aG dialout "$USER"` in a terminal. Log out of the entire desktop session and log back in. Verify membership with `id -nG` and retry the upload.

## Documentation languages

English is the primary language for development, including code comments, tests, and technical investigations. The README and user guides are maintained as separate English and Finnish documents. The guides will live at `docs/user-guide.md` and `docs/user-guide.fi.md` once the first workflow is available.

## Repository structure

| Path | Purpose |
|---|---|
| `app/pyproject.toml` | Python package, CLI and GUI entry points, and optional PySide6 dependency. |
| `app/src/lorawan_manager/core/` | Shared provisioning, PlatformIO, USB, ChirpStack, and OTA logic. |
| `app/src/lorawan_manager/cli.py` | Command-line interface for development and automation. |
| `app/src/lorawan_manager/gui/` | Qt Widgets setup wizard, progress, logs, and field-level tooltips. |
| `firmware/` | PlatformIO targets, sensor drivers, serial provisioning, NVS, and Wi-Fi OTA. |
| `profiles/` | Board and device profiles, recommended pins, and supported payload versions. |
| `payloads/` | Versioned byte layouts, ChirpStack codecs, and test vectors. |
| `tests/` | Application, codec, and provisioning recovery tests. |
| `.github/workflows/` | Firmware builds and tests for pull requests. |
| `LICENSE` | MIT license for the project's own code. |

The CLI and GUI use the same Python functions. The GUI runs builds and transfers in the background. The app installs a pinned PlatformIO Core version in its own Python virtual environment and fetches the tools and libraries required by each target. Start with the drain sensor's `esp32dev` configuration.

Build one application binary per compatible target. Target compatibility depends on the ESP32 family, flash layout and size, and compiled drivers. NVS selects the device profile and supported pin overrides. Record the build target, firmware version, and supported NVS and payload versions with each binary.

## Build and test the imported firmware

The firmware was imported from [the drain sensor repository at commit `890d4b3`](https://github.com/ollavarma-create/lorawan-foundation-drain-sensor/tree/890d4b34fb9b135dcbd34c697629ca5ac21b0bcd). From the repository root, with PlatformIO Core 6.1.18 and Node.js available, run:

```sh
pio run --project-dir firmware --environment esp32dev
node --test tests/drain-decoder.test.cjs
```

The build produces `firmware/.pio/build/esp32dev/firmware.bin`. It can compile with placeholder credentials. Before flashing a device for bench use, copy `firmware/src/secrets.example.h` to `firmware/src/secrets.local.h` and configure local credentials. The firmware remains a prototype with known electrode and battery measurement issues.

## Foundation drain sensor bench test

Use a USB-powered ESP32-WROOM-32D development board, an 868 MHz RFM95W with an antenna, and a switch or jumper. Check that GPIO27 is free in the board and radio profile. Configure it as an input with a pull-up and connect the switch between GPIO27 and ground. Open means dry and closed means wet. Leave the electrode excitation pin disconnected. Validate the electrode circuit and battery measurement separately before a field trial.

Keep the two-byte drain sensor payload. Byte 0 is the water state. Byte 1 is a fixed simulated battery reading. The starting vectors are `00 32` for dry and `01 32` for wet, both with a simulated 50% battery value.

| Step | Acceptance criterion |
|---|---|
| Build and USB | The app installs the toolchain, builds and flashes the firmware, and reads the DevEUI. |
| Provisioning | Device settings are stored in NVS. The device appears in the selected ChirpStack test application, joins via OTAA, and sends an uplink. |
| Uplink | Both switch positions produce the expected raw bytes and decoded `water` value. The latest uplink time is visible. MQTT verification in Home Assistant is optional. |
| Downlink | ChirpStack accepts an interval change into its queue. Device status or later uplink timing confirms the change. Verify that the interval survives reboot. |
| OTA | A downlink opens Wi-Fi maintenance mode. The app checks target compatibility and partition size, uploads the binary, and verifies the new firmware version and a fresh uplink under the same DevEUI. Settings are retained. |

## Run the device manager

With Git and Python installed, clone the repository and launch the app.

```sh
git clone https://github.com/ollavarma-create/lorawan-device-manager.git
cd lorawan-device-manager
python -m venv .venv
.venv/bin/python -m pip install -e 'app[gui]'
.venv/bin/lorawan-manager-gui
```

Build the drain bench firmware with `.venv/bin/lorawan-manager build`.

For the physical test, set local credentials before building, fit the antenna, and use USB power. Connect a switch between GPIO27 and ground and leave the electrode drive disconnected. With the radio wired according to the firmware pin definitions, register the device in the ChirpStack test application and load `payloads/drain-v1/decode.js`. Check for `00 32` when open and `01 32` when closed. The bench firmware reads the GPIO and supplies a fixed battery value of 50%. The GUI builds the file. Flashing and ChirpStack registration are manual in this version.

The bench target prints its DevEUI at 115200 baud and uses a 60-second default interval on a fresh configuration.

```sh
.venv/bin/pio run -d firmware -e drain_bench -t upload --upload-port /dev/ttyUSB0
.venv/bin/pio device monitor --port /dev/ttyUSB0 --baud 115200
```

## Connect to ChirpStack

Open **ChirpStack connections…**. In ChirpStack v4, open the target tenant, select **API Keys**, and create a tenant key. Copy the tenant UUID from its browser URL. Enter the key and the gRPC address in `host:port` format. A typical direct installation uses port 8080. Match **Use TLS** to the endpoint. Use plaintext only on a trusted network. **Test connection** lists the tenant's applications and device profiles.

Enter the existing Wi-Fi network's SSID, Wi-Fi password, and separate OTA password for later provisioning. The app remembers the address, tenant ID, TLS preference and SSID locally. Select **Save Wi-Fi and OTA passwords** to store passwords for one network in the system credential store, replacing any previous network. **Forget saved passwords** removes them. Configure the MCP9808 board separately under **Wi-Fi OTA…**. Select **Remember API key** and **Apply API key preference** to save the ChirpStack token in the system credential store. Reuse an existing token if you still have it. An application groups devices and their integrations. Each registered device uses a tenant-level device profile, which defines its LoRaWAN settings and payload codec. Device registration and USB configuration are separate implementation steps.

### Drain bench profile and downlinks

Run **ChirpStack connections… → Test connection**, close the settings window, select a local drain bench plan and open **Drain tools…**. Check the active server and tenant before making changes.

Use **Check drain profile** to compare the radio settings and JavaScript codec with the drain bench template. A different script is reported as unverified. **Create drain bench profile…** previews the template and asks for confirmation before writing it to the tenant. A matching existing profile with the template name is reused. For manual setup, **Copy drain decoder** copies the code for ChirpStack's Custom JavaScript codec.

After the device is registered with the compatible profile, select its application, click **Load devices for downlink**, and select the device by name and DevEUI. The app asks for confirmation and adds an unconfirmed fPort 1 item to the existing ChirpStack queue.

| Command | Payload | Expected device behavior |
|---|---|---|
| Change transmit interval | `01 HH LL`, big-endian seconds, 60–65,535 | Stores the new interval on the device. For 60 seconds use `01 00 3C`. |
| Start Wi-Fi OTA mode | `02 MM`, 1–255 minutes | Enters OTA mode on the wake after receiving the command. For 5 minutes use `02 05`. Configure Wi-Fi on the device first. |

Queue acceptance is separate from delivery and execution. The profile's 60-second expected uplink interval is a server-side expectation. A downlink changes the device's sleep interval.

## NVS and application settings

The existing drain firmware stores the transmit interval, JoinEUI, and AppKey in NVS. The first adaptation adds serial provisioning, Wi-Fi and OTA settings, and pin selection. Show configuration status without exposing secrets in logs.

| NVS setting | Purpose |
|---|---|
| Configuration schema version | Validates settings and allows migration from known older schemas. |
| Device profile and pin overrides | Selects compiled drivers and validated pins. Check for conflicts and input or output capability. |
| JoinEUI and AppKey | OTAA credentials. Generate an individual AppKey for each new device. For LoRaWAN 1.0.x, supply it as `nwk_key` to the ChirpStack v4 gRPC API. |
| Transmit interval in seconds | Defaults to the device profile value. Persist downlink changes across reboot. |
| OTA enable flag, Wi-Fi SSID and password, and separate OTA password | Connects the ESP32 to the specified Wi-Fi network during maintenance. |
| Persistent LoRaWAN join state | Preserve DevNonce state through ordinary OTA and configuration changes, even when a reboot requires a new join. |

Read the DevEUI from the firmware. A MAC-derived DevEUI requires no separate NVS setting. The desktop app needs the ChirpStack gRPC address and tenant API key. The OS credential store can hold the API key and OTA password. List applications and device profiles through the API. Check the codec against the declared payload version and test vectors. Show an unverified status when compatibility cannot be established.

## Setup wizard and tooltips

1. Test the ChirpStack connection and list accessible applications and device profiles.
2. Select the USB serial port and identify the device once compatible firmware is running.
3. Select the device and ChirpStack profiles. Review the pin suggestions and codec compatibility, and enter Wi-Fi details if OTA is enabled.
4. Flash and provision the device. Configure the same DevEUI and AppKey in ChirpStack before the first join. If setup is interrupted, show the incomplete step and reuse the same credentials when resuming.
5. Verify the first uplink. Show registration, network join, and first measurement separately. Report queued downlinks separately from changes verified on the device.

Following the Ouman EH203 application pattern, each tooltip explains what a setting does and where its value comes from. Show blocking errors directly in the wizard.

| Field or status | Example tooltip |
|---|---|
| ChirpStack address | Enter the gRPC host and port. The connection test lists the applications this API key can access. |
| API key | Create a key under the selected tenant in ChirpStack. The app uses it for device registration and the downlink queue. |
| DevEUI | The device's LoRaWAN identifier. The app reads it from the ESP32 over USB. |
| AppKey | The device's secret join key. The ESP32 and ChirpStack use the same value. |
| Device profile | Defines LoRaWAN settings and the codec. The codec must support the firmware's payload version. |
| GPIO27 | In the bench test, an open switch means dry. Closing the switch connects GPIO27 to ground and reports wet. |
| OTA Wi-Fi network | The ESP32 joins this network during the update. The computer must be able to reach it there. |
| OTA password | Authenticates the updater. Enter the Wi-Fi network password in its own field. |
| Downlink queued | A sleeping Class A device can receive the command after its next uplink. A queued command is still awaiting delivery. |

### DevNonce troubleshooting

When ChirpStack reports that a DevNonce was already used, show that reason and help the user verify the DevEUI and whether USB flashing erased NVS. Flag a full flash erase before it runs. If a DevNonce history reset is added, scope it to the verified DevEUI and require separate confirmation. Keep DevNonce history, device activation, and the downlink queue distinct in the interface.

## Implementation order

1. Build the existing drain firmware reproducibly and test the decoder with both switch states.
2. Implement local builds, USB provisioning, and ChirpStack registration in the CLI. Reuse those operations in Qt.
3. Verify downlink, OTA, and settings retention on the same bench device.
4. Add an I²C profile such as MCP9808. Verify decimal temperature with a versioned payload before adding BME280 and AHT20 + BMP280 profiles.

## References

- [Foundation drain sensor firmware and codec](https://github.com/ollavarma-create/lorawan-foundation-drain-sensor)
- [BME280 environment sensor firmware and OTA guide](https://github.com/ollavarma-create/lorawan-environment-sensor)
- [ChirpStack v4 gRPC API](https://www.chirpstack.io/docs/chirpstack/api/grpc.html)
- Use the earlier setup notes as background for Pi 5 and WM1302 diagnostics, MQTT troubleshooting, and USB and OTA recovery.
