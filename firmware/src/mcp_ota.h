#pragma once

#include <atomic>
#include <ArduinoOTA.h>
#include <WiFi.h>
#include <WiFiUdp.h>

// The USB channel carries credentials. Downlinks only open a timed window.
struct OtaConfig {
  char ssid[33];
  char wifi[64];
  char password[64];
};

static void dumpSsid(const char* label, const char* ssid) {
  Serial.printf("[WiFi] %s len=%u: ", label, (unsigned)strlen(ssid));
  for (size_t i = 0; i < strlen(ssid); i++) Serial.printf("%02x ", (unsigned char)ssid[i]);
  Serial.println();
}

static bool readOta(OtaConfig &config) {
  Preferences store;
  if (!store.begin("mcp-wifi", true)) return false;
  size_t count = store.isKey("config1") ? store.getBytes("config1", &config, sizeof(config)) : 0;
  store.end();
  return count == sizeof(config) && config.ssid[0] && !config.ssid[32] &&
         !config.wifi[63] && !config.password[63] &&
         strlen(config.wifi) >= 8 && strlen(config.password) >= 8;
}

static bool decodeField(char *hex, char *out, size_t capacity, size_t minimum) {
  if (!hex) return false;
  size_t len = strlen(hex);
  if (len % 2 || len / 2 < minimum || len / 2 >= capacity) return false;
  for (size_t i = 0; i < len; i += 2) {
    int a = nibble(hex[i]), b = nibble(hex[i+1]);
    if (a < 0 || b < 0 || !(a | b)) return false;
    out[i/2] = (a << 4) | b;
  }
  return true;
}

static bool saveOta(char *fields) {
  OtaConfig config{}, check{};
  char *cursor = nullptr;
  if (!decodeField(strtok_r(fields, " ", &cursor), config.ssid, sizeof(config.ssid), 1) ||
      !decodeField(strtok_r(nullptr, " ", &cursor), config.wifi, sizeof(config.wifi), 8) ||
      !decodeField(strtok_r(nullptr, " ", &cursor), config.password, sizeof(config.password), 8) ||
      strtok_r(nullptr, " ", &cursor)) return false;
  Preferences store;
  if (!store.begin("mcp-wifi", false)) return false;
  size_t count = store.putBytes("config1", &config, sizeof(config));
  store.end();
  return count == sizeof(config) && readOta(check) && !memcmp(&config, &check, sizeof(config));
}

static bool answerProbe(WiFiUDP &probe, const char *request, const char *reply) {
  if (probe.parsePacket() <= 0) return false;
  char buf[32] = {};
  int count = probe.read((uint8_t*)buf, sizeof(buf)-1);
  probe.flush();
  if (count != (int)strlen(request) || strcmp(buf, request)) return false;
  probe.beginPacket(probe.remoteIP(), probe.remotePort());
  probe.write((const uint8_t*)reply, strlen(reply));
  return probe.endPacket() == 1;
}

static void markOtaBoot() {
  Preferences store;
  if (store.begin("mcp-wifi", false)) {
    store.putBool("verify", true);
    store.end();
  }
}

// Wi-Fi events run on another FreeRTOS task. Keep serial output on the main task.
static std::atomic<int> disconnectReason{0};

static void recordDisconnect(WiFiEvent_t, WiFiEventInfo_t info) {
  disconnectReason.store(info.wifi_sta_disconnected.reason);
}

static const char *authLabel(wifi_auth_mode_t mode) {
  switch (mode) {
    case WIFI_AUTH_OPEN: return "Open";
    case WIFI_AUTH_WEP: return "WEP";
    case WIFI_AUTH_WPA_PSK: return "WPA";
    case WIFI_AUTH_WPA2_PSK: return "WPA2";
    case WIFI_AUTH_WPA_WPA2_PSK: return "WPA/WPA2";
    case WIFI_AUTH_WPA2_ENTERPRISE: return "Enterprise";
    case WIFI_AUTH_WPA3_PSK: return "WPA3";
    case WIFI_AUTH_WPA2_WPA3_PSK: return "WPA2/WPA3";
    default: return "Other";
  }
}

static void checkTarget(const char *ssid) {
  int n = WiFi.scanNetworks(false, true, false, 250);
  Serial.printf("[WiFi] Scan result: %d\n", n);
  dumpSsid("target", ssid);
  for (int i = 0; i < n; ++i) {
    String name = WiFi.SSID(i);
    bool match = name == ssid;
    // Keep control characters from nearby SSIDs out of the serial protocol.
    for (unsigned j = 0; j < name.length(); ++j) {
      if ((uint8_t)name[j] < 32 || name[j] == 127) name[j] = '?';
    }
    Serial.printf("[WiFi] %-24s ch=%2d RSSI=%d auth=%s %s\n",
                  name.c_str(), (int)WiFi.channel(i), (int)WiFi.RSSI(i),
                  authLabel(WiFi.encryptionType(i)), match ? "MATCH" : "");
    dumpSsid("scan", WiFi.SSID(i).c_str());
  }
  WiFi.scanDelete();
}

static bool connectOta(const OtaConfig &config, const char *host, bool scan) {
  WiFi.persistent(false);
  WiFi.setHostname(host);
  if (!WiFi.mode(WIFI_STA)) {
    Serial.println("[WiFi] STA_INIT_FAILED");
    return false;
  }
  Serial.printf("[WiFi] STA MAC %s\n", WiFi.macAddress().c_str());
  WiFi.setSleep(false);
  if (scan) checkTarget(config.ssid);
  disconnectReason.store(0);
  Serial.println("[WiFi] Joining access point");

  wl_status_t initial = WiFi.begin(config.ssid, config.wifi);
  if (initial == WL_CONNECT_FAILED) Serial.println("[WiFi] WiFi.begin returned WL_CONNECT_FAILED");
  uint32_t start = millis();
  int lastReason = 0;
  bool associated = false;
  while (WiFi.status() != WL_CONNECTED && millis() - start < 30000UL) {
    int reason = disconnectReason.exchange(0);
    if (reason && reason != lastReason) {
      lastReason = reason;
      Serial.printf("[WiFi] DISCONNECTED %d %s\n", reason,
                    WiFi.disconnectReasonName((wifi_err_reason_t)reason));
    }
    bool linked = (WiFi.getStatusBits() & STA_CONNECTED_BIT) != 0;
    if (linked && !associated) Serial.println("[WiFi] Associated; waiting for DHCP");
    associated = linked;
    delay(50);
  }
  if (WiFi.status() != WL_CONNECTED) {
    if (WiFi.getStatusBits() & STA_CONNECTED_BIT) Serial.println("[WiFi] DHCP_TIMEOUT");
    else Serial.printf("[WiFi] LINK_FAILED %d\n", lastReason);
    return false;
  }
  Serial.printf("[WiFi] IPv4 %s gateway=%s DNS=%s RSSI=%d dBm\n",
                WiFi.localIP().toString().c_str(), WiFi.gatewayIP().toString().c_str(),
                WiFi.dnsIP().toString().c_str(), (int)WiFi.RSSI());
  return true;
}


static void otaWindow(unsigned minutes, bool verifyOnly = false, bool debug = false) {
  OtaConfig config{};
  if (minutes < 1 || minutes > 15 || !readOta(config)) {
    Serial.println("[OTA1] Missing credentials or invalid duration");
    return;
  }
  char host[24], identity[72];
  snprintf(host, sizeof(host), "mcp-%016llx", devEUI);
  Serial.println("[OTA1] Connecting");
  if (connectOta(config, host, debug && !verifyOnly)) {
    uint32_t start;
    WiFiUDP probe;
    if (!probe.begin(3234)) {
      Serial.println("[OTA1] Identity port failed");
    } else if (verifyOnly) {
      // Read-only boot confirmation. Never reopen the update service after restart.
      snprintf(identity, sizeof(identity), "MCP9808-BOOT1 %016llx %s", devEUI, ESP.getSketchMD5().c_str());
      Serial.printf("[OTA1] Booted %s\n", identity);
      start = millis();
      // UDP delivery is not guaranteed. Let the manager retry a lost reply.
      unsigned replies = 0;
      uint32_t firstReply = 0;
      while (millis() - start < 15000UL && (!replies || millis() - firstReply < 5000UL)) {
        if (answerProbe(probe, "MCP9808-BOOT1?", identity)) {
          if (!replies) firstReply = millis();
          ++replies;
        }
        delay(10);
      }
      Serial.printf("[OTA1] Boot replies sent: %u\n", replies);
    } else {
      snprintf(identity, sizeof(identity), "MCP9808-OTA1 %016llx", devEUI);
      ArduinoOTAClass updater;
      updater.setHostname(host);
      updater.setPort(3232);
      updater.setPassword(config.password);
      updater.onEnd(markOtaBoot);
      updater.begin();
      Serial.printf("[OTA1] READY %s %u\n", WiFi.localIP().toString().c_str(), minutes);
      start = millis();
      while (WiFi.status() == WL_CONNECTED && millis() - start < minutes * 60000UL) {
        updater.handle();
        answerProbe(probe, "MCP9808-OTA1?", identity);
        delay(5);
      }
      updater.end();
    }
    probe.stop();
  } else {
    Serial.println("[OTA1] Wi-Fi connection failed");
  }
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  Serial.println("[OTA1] Closed");
}

static void reportOtaBoot() {
  Preferences store;
  if (!store.begin("mcp-wifi", false)) return;
  bool cleared = store.isKey("verify") && store.getBool("verify", false) && store.remove("verify");
  store.end();
  if (cleared) otaWindow(1, true);
}

static void otaCommand(char *line) {
  char expected[17];
  snprintf(expected, sizeof(expected), "%016llx", devEUI);
  if (!strcmp(line, "OTAINFO1")) {
    OtaConfig config{};
    Serial.printf("[OTA1] BOARD %s %s\n", expected, readOta(config) ? "SET" : "EMPTY");
    return;
  }
  if (strlen(line) > 22 && !strncmp(line + 5, expected, 16) && line[21] == ' ') {
    if (!strncmp(line, "CFG1 ", 5) && saveOta(line + 22)) {
      Serial.printf("[OTA1] SAVED %s\n", expected);
      return;
    }
    bool debug = strlen(line) == 30 && !strcmp(line + 24, " DEBUG");
    if (!strncmp(line, "RUN1 ", 5) && (strlen(line) == 24 || debug) &&
        isDigit(line[22]) && isDigit(line[23])) {
      otaWindow(atoi(line + 22), false, debug);
      return;
    }
  }
  Serial.println("[OTA1] REJECTED");
}
