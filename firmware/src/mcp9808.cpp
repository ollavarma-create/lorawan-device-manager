#ifdef MCP9808_BENCH
#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <Preferences.h>
#include <RadioLib.h>
#include <esp_mac.h>

#ifndef BENCH_INTERVAL
#define BENCH_INTERVAL 60
#define MCP_PIN_SDA 21
#define MCP_PIN_SCL 22
#define MCP_PIN_SCK 18
#define MCP_PIN_MOSI 23
#define MCP_PIN_MISO 19
#define MCP_PIN_NSS 5
#define MCP_PIN_DIO0 4
#define MCP_PIN_DIO1 26
#define MCP_PIN_RESET 14
#endif

static constexpr uint8_t sensorAddress = 0x18;
static constexpr uint32_t intervalMs = BENCH_INTERVAL * 1000UL;
static SX1276 radio = new Module(MCP_PIN_NSS, MCP_PIN_DIO0, MCP_PIN_RESET, MCP_PIN_DIO1);
static LoRaWANNode node(&radio, &EU868);
static Preferences preferences;
static bool networkReady = false;
static uint32_t lastSample;
static uint64_t devEUI;
struct Credentials {
  uint64_t join;
  uint8_t key[16];
};
static Credentials credentials{};
static bool storageReady = false;
static bool fresh = false;

static int nibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

// SET1 <DevEUI> <JoinEUI> <AppKey>. Never echo the input or replace an identity.
static bool provision(const char *line) {
  if (!fresh || strlen(line) != 71 || strncmp(line, "SET1 ", 5) ||
      line[21] != ' ' || line[38] != ' ') return false;
  Credentials next{};
  uint64_t target = 0;
  bool any = false;
  for (int i = 0; i < 16; ++i) {
    int a = nibble(line[5+i]), b = nibble(line[22+i]);
    int hi = nibble(line[39+2*i]), lo = nibble(line[40+2*i]);
    if (a < 0 || b < 0 || hi < 0 || lo < 0) return false;
    target = (target << 4) | a;
    next.join = (next.join << 4) | b;
    next.key[i] = (hi << 4) | lo;
    any |= next.key[i] != 0;
  }
  if (!any || target != devEUI || !next.join) return false;
  if (preferences.putBytes("otaa1", &next, sizeof(next)) != sizeof(next)) return false;
  fresh = false;
  Credentials check{};
  return preferences.getBytes("otaa1", &check, sizeof(check)) == sizeof(check) &&
         !memcmp(&next, &check, sizeof(next));
}

#include "mcp_ota.h"

static void handleUSB() {
  static char line[384];
  static size_t n = 0;
  while (Serial.available()) {
    int c = Serial.read();
    if (c == '\n') {
      line[n] = 0;
      if (!strcmp(line, "INFO1")) {
        Serial.printf("[USB1] %016llX %s %u\n", devEUI, fresh ? "READY" : "LOCKED", BENCH_INTERVAL);
      } else if (!strcmp(line, "OTAINFO1") || !strncmp(line, "CFG1 ", 5) || !strncmp(line, "RUN1 ", 5)) {
        otaCommand(line);
      } else if (provision(line)) {
        Serial.println("[USB1] SAVED");
        Serial.flush();
        ESP.restart();
      } else {
        Serial.println("[USB1] REJECTED");
      }
      memset(line, 0, sizeof(line));
      n = 0;
    } else if (n < sizeof(line)-1) {
      line[n++] = c;
    }
  }
}

static bool readRegister(uint8_t reg, uint16_t &value) {
  Wire.beginTransmission(sensorAddress);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(sensorAddress, (uint8_t)2) != 2) {
    return false;
  }
  value = (uint16_t)Wire.read() << 8;
  value |= Wire.read();
  return true;
}

static bool temperature(int16_t &units) {
  uint16_t manufacturer, device, raw;
  if (!readRegister(0x06, manufacturer) || manufacturer != 0x0054 ||
      !readRegister(0x07, device) || (device >> 8) != 0x04 ||
      !readRegister(0x05, raw)) {
    return false;
  }
  // Bits 15..13 are alert flags. The signed value is in sixteenths of a degree.
  units = (raw & 0x0FFF) - ((raw & 0x1000) ? 4096 : 0);
  return units >= -40 * 16 && units <= 125 * 16;
}

static bool activate() {
  if (node.isActivated()) return true;
  int16_t state = node.activateOTAA();
  // Save the nonce state even when a join accept is lost.
  const size_t size = RADIOLIB_LORAWAN_NONCES_BUF_SIZE;
  if (preferences.putBytes("nonces", node.getBufferNonces(), size) != size) {
    Serial.println("[join] Cannot persist nonce state. Stopping radio attempts.");
    networkReady = false;
    return false;
  }
  Serial.printf("[join] RadioLib status %d\n", state);
  bool joined = state == RADIOLIB_LORAWAN_NEW_SESSION || state == RADIOLIB_LORAWAN_SESSION_RESTORED;
  Serial.println(joined ? "[OTAA] Joined" : "[OTAA] Join failed");
  return joined;
}

static bool startRadio(uint64_t devEUI) {
  SPI.begin(MCP_PIN_SCK, MCP_PIN_MISO, MCP_PIN_MOSI, MCP_PIN_NSS);
  int16_t state = radio.begin(868.1);
  Serial.printf("[RFM95W] begin %d\n", state);
  if (state != RADIOLIB_ERR_NONE) return false;

  storageReady = preferences.begin("mcp9808", false);
  if (!storageReady) {
    Serial.println("[OTAA] NVS unavailable.");
    return false;
  }
  if (!preferences.isKey("otaa1")) {
    fresh = !preferences.isKey("nonces");
    Serial.println(fresh ? "[OTAA] No key configured. Serial measurements only." :
                           "[OTAA] Existing nonce state. USB provisioning locked.");
    return false;
  }
  if (preferences.getBytes("otaa1", &credentials, sizeof(credentials)) != sizeof(credentials)) {
    Serial.println("[OTAA] Invalid credentials in NVS.");
    return false;
  }
  state = node.beginOTAA(credentials.join, devEUI, nullptr, credentials.key);
  if (state != RADIOLIB_ERR_NONE) {
    Serial.printf("[OTAA] Initialization failed (%d). Check NVS.\n", state);
    return false;
  }
  if (preferences.isKey("nonces")) {
    uint8_t saved[RADIOLIB_LORAWAN_NONCES_BUF_SIZE];
    if (preferences.getBytes("nonces", saved, sizeof(saved)) != sizeof(saved) ||
        node.setBufferNonces(saved) != RADIOLIB_ERR_NONE) {
      Serial.println("[OTAA] Stored nonce state invalid. Check device credentials.");
      return false;
    }
  }
  return true;
}

static void sample() {
  lastSample = millis();
  int16_t units;
  if (!temperature(units)) {
    Serial.println("[MCP9808] Check sensor at 0x18, SDA, SCL and supply. Uplink skipped.");
    return;
  }
  uint16_t raw = static_cast<uint16_t>(units);
  uint8_t payload[] = {static_cast<uint8_t>(raw >> 8), static_cast<uint8_t>(raw)};
  Serial.printf("[MCP9808] %.4f C | fPort 2 | %02X %02X\n", units / 16.0, payload[0], payload[1]);
  if (networkReady && activate()) {
    uint8_t down[256] = {};
    size_t length = 0;
    LoRaWANEvent_t event{};
    int16_t state = node.sendReceive(payload, sizeof(payload), 2, down, &length, false, nullptr, &event);
    Serial.printf("[uplink] RadioLib status %d\n", state);
    if (state > 0 && event.fPort == 1 && length == 2 && down[0] == 0x02) otaWindow(down[1]);
  }
}

void setup() {
  Serial.setRxBufferSize(512);
  Serial.begin(115200);
  delay(600);
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  devEUI = ((uint64_t)mac[0] << 56) | ((uint64_t)mac[1] << 48) |
                    ((uint64_t)mac[2] << 40) | (0xFFFEULL << 24) |
                    ((uint64_t)mac[3] << 16) | ((uint64_t)mac[4] << 8) | mac[5];
  Serial.printf("\nMCP9808 bench | DevEUI %016llX | interval %u s\n", devEUI, BENCH_INTERVAL);
  WiFi.onEvent(recordDisconnect, ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  reportOtaBoot();
  Wire.begin(MCP_PIN_SDA, MCP_PIN_SCL);
  networkReady = startRadio(devEUI);
  sample();
}

void loop() {
  handleUSB();
  if (millis() - lastSample >= intervalMs) sample();
  delay(10);
}
#endif
