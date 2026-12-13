#pragma once

// ============================================================
// settings.h – Foundation drain sensor
// ============================================================

#define FW_VERSION "1.0.0"

// -----------------------------------------------
// Wi-Fi is used for OTA updates
// Optional local credentials; never commit secrets.
#if __has_include("secrets.local.h")
#include "secrets.local.h"
#endif
#ifndef DEFAULT_WIFI_SSID
#define DEFAULT_WIFI_SSID ""
#endif
#ifndef DEFAULT_WIFI_PASS
#define DEFAULT_WIFI_PASS ""
#endif

// OTA
#define OTA_HOSTNAME_PREFIX "drain-"
#ifndef OTA_PASSWORD
#define OTA_PASSWORD ""
#endif
#define OTA_TIMEOUT_SEC     300

// -----------------------------------------------
// LoRaWAN keys must match ChirpStack
// DevEUI is derived from the MAC address
#ifndef DEFAULT_JOIN_EUI
#define DEFAULT_JOIN_EUI 0x0000000000000000ULL
#endif
#ifndef DEFAULT_APP_KEY
#define DEFAULT_APP_KEY { 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 }
#endif

// -----------------------------------------------
// Battery measurement – 3×AA, voltage divider 100k+100k
//
// Wiring:
//   VBATT ── R1(100k) ──┬── BATT_ADC_GPIO
//                        │
//                       R2(100k)
//                        │
//                     BATT_GND_GPIO (OUTPUT LOW = measurement active)
//
// 3×AA at 4.5 V gives 2.25 V at the ADC
//       3.6 V lower limit gives 1.8 V at the ADC
#define BATT_GND_GPIO       32
#define BATT_ADC_GPIO       34
#define BATT_DIVIDER_RATIO  2.0f
#define BATT_SAMPLES        8
#define BATT_WARMUP_MS      5
#define BATT_MIN_V          3.6f    // Battery estimate lower bound
#define BATT_MAX_V          4.5f    // Nominal full 3×AA pack
#define BATT_ADC_MAX        4095

// -----------------------------------------------
// Deep sleep – default interval is one hour
#if defined(DRAIN_BENCH)
#define DEFAULT_SLEEP_SEC   60
#else
#define DEFAULT_SLEEP_SEC   3600
#endif

// -----------------------------------------------
// Water sensor: resistive electrode pair
//
// Wiring:
//   WATER_EXCITE_GPIO ──── Electrode 1
//                                   ~~~ (conductive water) ~~~
//   WATER_SENSE_GPIO  ──── Electrode 2
//   (ESP32 internal pull-up ~45kΩ → 3.3V)
//
// Excitation runs only during measurement (~10 ms). Validate the circuit before field use.
#define WATER_EXCITE_GPIO   26
#define WATER_SENSE_GPIO    27

// -----------------------------------------------
// RFM95W (SX1276)
#define RFM_CS_PIN          5
#define RFM_DIO0_PIN        4
#define RFM_RST_PIN         RADIOLIB_NC
#define RFM_DIO1_PIN        RADIOLIB_NC

// -----------------------------------------------
// NVS namespace
#define NVS_NS              "drain"

// -----------------------------------------------
// Fixed pin assignment – ESP32-WROOM-32D
struct PinConfig {
  int8_t sda  = 21;   // Unused (no I2C sensor)
  int8_t scl  = 22;   // Unused
  int8_t sck  = 18;   // RFM95W SPI
  int8_t mosi = 23;
  int8_t miso = 19;
};

#define BOARD_PINS_KNOWN
static inline PinConfig getDefaultPinConfig() {
  return PinConfig{};
}
