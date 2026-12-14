#ifdef MCP9808_BENCH
#include <Arduino.h>
#include <Wire.h>
#include <SPI.h>
#include <Preferences.h>
#include <RadioLib.h>
#include <esp_mac.h>

#if __has_include("mcp9808.local.h")
#include "mcp9808.local.h"
#else
#include "mcp9808.example.h"
#endif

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
static uint8_t appKey[16] = MCP_APP_KEY;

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
  return state == RADIOLIB_LORAWAN_NEW_SESSION || state == RADIOLIB_LORAWAN_SESSION_RESTORED;
}

static bool startRadio(uint64_t devEUI) {
  SPI.begin(MCP_PIN_SCK, MCP_PIN_MISO, MCP_PIN_MOSI, MCP_PIN_NSS);
  int16_t state = radio.begin(868.1);
  Serial.printf("[RFM95W] begin %d\n", state);
  if (state != RADIOLIB_ERR_NONE) return false;

  bool configured = false;
  for (uint8_t b : appKey) configured |= b != 0;
  if (!configured) {
    Serial.println("[OTAA] No key configured. Serial measurements only.");
    return false;
  }
  // A null network key selects LoRaWAN 1.0.x in RadioLib.
  state = node.beginOTAA(MCP_JOIN_EUI, devEUI, nullptr, appKey);
  if (state != RADIOLIB_ERR_NONE || !preferences.begin("mcp9808", false)) {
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
    int16_t state = node.sendReceive(payload, sizeof(payload), 2, false);
    Serial.printf("[uplink] RadioLib status %d\n", state);
  }
}

void setup() {
  Serial.begin(115200);
  delay(600);
  uint8_t mac[6];
  esp_read_mac(mac, ESP_MAC_WIFI_STA);
  uint64_t devEUI = ((uint64_t)mac[0] << 56) | ((uint64_t)mac[1] << 48) |
                    ((uint64_t)mac[2] << 40) | (0xFFFEULL << 24) |
                    ((uint64_t)mac[3] << 16) | ((uint64_t)mac[4] << 8) | mac[5];
  Serial.printf("\nMCP9808 bench | DevEUI %016llX | interval %u s\n", devEUI, BENCH_INTERVAL);
  Wire.begin(MCP_PIN_SDA, MCP_PIN_SCL);
  networkReady = startRadio(devEUI);
  sample();
}

void loop() {
  if (millis() - lastSample >= intervalMs) sample();
  delay(10);
}
#endif
