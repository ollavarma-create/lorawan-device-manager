#pragma once
#include <Arduino.h>
#include "settings.h"

// ============================================================
// water_sensor.h – Resistive water sensor
//
// Wiring:
//   WATER_EXCITE_GPIO ──── Electrode 1
//                                   ~~~ (conductive water) ~~~
//   WATER_SENSE_GPIO  ──── Electrode 2
//
//   The internal pull-up (~45 kΩ) holds SENSE high
//   when the electrodes are dry.
//
// Measurement sequence:
//   1. EXCITE: OUTPUT HIGH (~10 ms)
//   2. Read SENSE:
//      LOW = reports wet (electrode drive polarity still needs correction)
//      HIGH = reports dry
//   3. EXCITE: INPUT (no drive during sleep)
//
// Electrolysis:
//   24 wakeups per day at 10 ms give 240 ms of drive time per day.
//   Validate electrode durability before field use.
//   
// ============================================================

static void waterSensorBegin() {
  pinMode(WATER_EXCITE_GPIO, INPUT);        // Default to high impedance
  pinMode(WATER_SENSE_GPIO,  INPUT_PULLUP); // Enable the internal pull-up
}

static bool waterDetected() {
  // Drive the excitation pin
  pinMode(WATER_EXCITE_GPIO, OUTPUT);
  digitalWrite(WATER_EXCITE_GPIO, HIGH);
  delay(10);  // Let the input settle

  bool wet = (digitalRead(WATER_SENSE_GPIO) == LOW);

  // Stop driving immediately to limit electrolysis
  pinMode(WATER_EXCITE_GPIO, INPUT);

  return wet;
}

static void waterSensorEnd() {
  pinMode(WATER_EXCITE_GPIO, INPUT);
  pinMode(WATER_SENSE_GPIO,  INPUT);  // Disable the pull-up before deep sleep
}
