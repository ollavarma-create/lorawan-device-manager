#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <ArduinoOTA.h>
#include "settings.h"

static void enterOtaMode(uint16_t timeoutSec) {
  WiFi.disconnect(true);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);

  uint32_t s0 = millis();
  int n = WiFi.scanNetworks(false, false, false, 250);
  Serial.printf("[WiFi] Scan %d nets in %lu ms\n", n, (unsigned long)(millis() - s0));

  bool found = false;
  for (int i = 0; i < n; i++) {
    if (WiFi.SSID(i) == DEFAULT_WIFI_SSID) {
      found = true;
      Serial.printf("[WiFi] Match %s ch=%d rssi=%d bssid=%s\n",
                    WiFi.SSID(i).c_str(), WiFi.channel(i), WiFi.RSSI(i),
                    WiFi.BSSIDstr(i).c_str());
    }
  }
  if (!found) {
    Serial.printf("[OTA] AP:ta '%s' ei näkynyt skannauksessa (%d verkkoa)\n",
                  DEFAULT_WIFI_SSID, n);
  }
  WiFi.scanDelete();

  if (strlen(DEFAULT_WIFI_PASS) > 0) {
    WiFi.begin(DEFAULT_WIFI_SSID, DEFAULT_WIFI_PASS);
  } else {
    WiFi.begin(DEFAULT_WIFI_SSID);
  }

  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 30000) {
    delay(500);
    Serial.print('.');
  }
  Serial.println();

  if (WiFi.status() != WL_CONNECTED) {
    Serial.printf("[OTA] Yhteys epäonnistui, status=%d\n", (int)WiFi.status());
    WiFi.disconnect(true);
    WiFi.mode(WIFI_OFF);
    return;
  }

  Serial.printf("[OTA] Yhdistetty, IP: %s\n", WiFi.localIP().toString().c_str());

  uint8_t mac[6];
  WiFi.macAddress(mac);
  char hostname[32];
  snprintf(hostname, sizeof(hostname), "%s%02x%02x%02x",
           OTA_HOSTNAME_PREFIX, mac[3], mac[4], mac[5]);

  ArduinoOTA.setHostname(hostname);
  if (strlen(OTA_PASSWORD) > 0) {
    ArduinoOTA.setPassword(OTA_PASSWORD);
  }
  ArduinoOTA.begin();

  t0 = millis();
  while (millis() - t0 < (uint32_t)timeoutSec * 1000UL) {
    ArduinoOTA.handle();
    delay(10);
  }

  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
}
