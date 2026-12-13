#pragma once
#include <Arduino.h>
#include "settings.h"

// ============================================================
// battery.h – Battery voltage measurement
//
// Wiring (defined in settings.h):
//   VBATT ── R1(100k) ──┬── BATT_ADC_GPIO
//                        │
//                       R2(100k)
//                        │
//                     BATT_GND_GPIO (OUTPUT LOW = measurement active)
//
// BATT_GND_GPIO INPUT = high impedance during deep sleep
// ============================================================

static void batteryBegin() {
  pinMode(BATT_ADC_GPIO, INPUT);
  pinMode(BATT_GND_GPIO, INPUT);
  // 11 dB attenuation: nominal ADC range 0–3.6V
  // Without attenuation, the divided 3×AA input can exceed the nominal 1.1 V range.
  analogSetPinAttenuation(BATT_ADC_GPIO, ADC_11db);
}

static float batteryVoltage() {
  pinMode(BATT_GND_GPIO, OUTPUT);
  digitalWrite(BATT_GND_GPIO, LOW);
  delay(BATT_WARMUP_MS);

  uint32_t sum = 0;
  for (int i = 0; i < BATT_SAMPLES; i++) {
    sum += analogRead(BATT_ADC_GPIO);
    delay(1);
  }
  uint32_t raw = sum / BATT_SAMPLES;

  pinMode(BATT_GND_GPIO, INPUT);

  float vadc  = (float)raw / BATT_ADC_MAX * 3.6f;  // 3.6V = 11dB full scale
  float vbatt = vadc * BATT_DIVIDER_RATIO;
  return vbatt;
}

static uint8_t batteryPercent(float vbatt) {
  if (vbatt <= BATT_MIN_V) return 0;
  if (vbatt >= BATT_MAX_V) return 100;
  return (uint8_t)((vbatt - BATT_MIN_V) / (BATT_MAX_V - BATT_MIN_V) * 100.0f);
}

static void batteryEnd() {
  pinMode(BATT_GND_GPIO, INPUT);
}
