/*
 * ============================================================================
 * LIBRA-TWIN v3 — Firmware ESP8266 (NodeMCU / Wemos D1 Mini)
 * MQTT + Dual RFID RC522 (Shared SPI) + 6x LED WS2812B + Buzzer
 * ============================================================================
 * Arsitektur:
 *   - Raspberry Pi 5 : Server (FastAPI + WebSocket UI + SQLite + Mosquitto MQTT)
 *   - ESP8266        : Edge Controller (LED WS2812B, Dual RC522 SPI, Buzzer)
 *
 * Pinout NodeMCU / Wemos D1 Mini (Aman Boot, Bebas Konflik):
 *   [Shared Hardware SPI - HSPI]
 *     SCK   = D5 (GPIO14) -> SCK RC522 #1 & #2
 *     MISO  = D6 (GPIO12) -> MISO RC522 #1 & #2
 *     MOSI  = D7 (GPIO13) -> MOSI RC522 #1 & #2
 *   [Dual RFID RC522 - 3.3V]
 *     RAK A (Reader 1) : SDA/SS = D1 (GPIO5)
 *     RAK B (Reader 2) : SDA/SS = D2 (GPIO4)
 *     RST (Gabung #1&#2): D0 (GPIO16)  *(atau boleh dihubungkan ke 3.3V)*
 *   [LED WS2812B - 6 LED D1..D6, Metode Diode-Drop 1N4007 + C5 100uF + R 330 ohm]
 *     DATA  = D4 (GPIO2) -> R 330 ohm -> DIN D1 -> ... -> D6
 *     VDD D1 = 5V (VU/VIN) -> Anoda 1N4007 -> Katoda (~4.3V) -> VDD D1 (+ C5 100uF ke GND)
 *     VDD D2..D6 = 5V (VU/VIN) langsung
 *   [Buzzer]
 *     Positif (+) = D8 (GPIO15)
 *     Negatif (-) = GND
 *
 * Library wajib: PubSubClient, ArduinoJson, MFRC522, Adafruit NeoPixel
 * ============================================================================
 */

#include <Arduino.h>
#include <SPI.h>
#include <ESP8266WiFi.h>
#include <WiFiUdp.h>
#include <WiFiClientSecureBearSSL.h>
#include <ESP8266HTTPClient.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <MFRC522.h>
#include <Adafruit_NeoPixel.h>

// ============================================================================
// 1. KONFIGURASI MULTI-WIFI & MQTT AUTO-SWITCH (HOLID <-> TELU-GUEST)
// ============================================================================
struct NetProfile {
  const char* ssid;
  const char* pass;
  const char* mqttHost;
  uint16_t mqttPort;
};

const NetProfile NET_PROFILES[] = {
  { "NAMA_WIFI_1",      "PASSWORD_WIFI_1",      "10.129.58.154", 1883 }, // Hotspot sementara
  { "NAMA_WIFI_2", "PASSWORD_WIFI_2", "10.219.0.8",    1883 }  // WiFi kampus Tel-U
};
const int NET_PROFILE_COUNT = sizeof(NET_PROFILES) / sizeof(NET_PROFILES[0]);
const char* MQTT_USER = "";
const char* MQTT_PASS = "";

// ============================================================================
// 2. KONFIGURASI NODE & PINOUT ESP8266 (NODEMCU / WEMOS D1 MINI)
// ============================================================================
const char* NODE_ID      = "esp8266-rak-a";
const char* TOPIC_PREFIX = "libra";
const char* FW_VERSION   = "3.2.2-esp8266";
const uint16_t DISCOVERY_UDP_PORT = 18830;
const char* FUNNEL_HW_URL = "https://raspberrypi.tail70b346.ts.net/api/hardware";

// Pinout sesuai wiring fisik NodeMCU v3 Anda:
//   - SPI bersama : SCK=D5 (GPIO14), MISO=D6 (GPIO12), MOSI=D7 (GPIO13)
//   - RFID RAK A  : SDA=D8 (GPIO15), RST=D3 (GPIO0)
//   - RFID RAK B  : SDA=D4 (GPIO2),  RST=3V (soft-reset via SPI / UINT8_MAX)
//   - LED WS2812B : DIN=D2 (GPIO4),  5V=VV, GND=GND
//   - Buzzer      : (+)=D1 (GPIO5),  (-)=GND
#define PIN_RFID1_SS    D8        // GPIO15 -> SDA RC522 #1 (RAK A)
#define PIN_RFID1_RST   D3        // GPIO0  -> RST RC522 #1 (RAK A)
#define PIN_RFID2_SS    D4        // GPIO2  -> SDA RC522 #2 (RAK B)
#define PIN_RFID2_RST   UINT8_MAX // RST RC522 #2 langsung ke 3V (soft-reset)

#define PIN_LED_DATA    D2        // GPIO4  -> DIN LED WS2812B
#define LED_COUNT       10        // Total 10 LED pada strip fisik saat ini (1 rak penuh)
#define LED_BRIGHTNESS 135        // ~53% agar 10 LED menyala terang & stabil di suplai USB 5V

#define PIN_BUZZER      D1        // GPIO5  -> Buzzer (+) ke GND
#define BUZZER_PASSIVE false      // Ubah ke true jika buzzer Anda tipe PASIF

// Pemetaan kompartemen -> rentang LED (start index, jumlah LED)
// 10 LED dibagi 2 kompartemen: A1 = LED 1..5 (index 0..4), A2 = LED 6..10 (index 5..9)
struct CompZone {
  const char* comp;
  uint16_t start;
  uint16_t count;
};

const int COMP_COUNT = 2;
const CompZone COMP_ZONES[COMP_COUNT] = {
  { "A1", 0, 5 }, // LED 1..5
  { "A2", 5, 5 }  // LED 6..10
};

const char* READER_NAMES[2] = { "RAK A1", "RAK A2" };

const unsigned long RFID_POLL_INTERVAL_MS = 45;
const unsigned long RFID_RELEASE_MS       = 600;
const unsigned long RFID_COOLDOWN_MS      = 2000;

// ============================================================================
// 3. OBJEK HARDWARE & JARINGAN
// ============================================================================
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
Adafruit_NeoPixel strip(LED_COUNT, PIN_LED_DATA, NEO_GRB + NEO_KHZ800);

MFRC522 rfidReaders[2] = {
  MFRC522(PIN_RFID1_SS, PIN_RFID1_RST),
  MFRC522(PIN_RFID2_SS, PIN_RFID2_RST)
};
byte rfidVersions[2] = { 0x00, 0x00 };

String topicCmd;
String topicRfid;
String topicStatus;

const uint32_t COL_OFF    = Adafruit_NeoPixel::Color(0, 0, 0);
const uint32_t COL_SEARCH = Adafruit_NeoPixel::Color(255, 165, 0);
const uint32_t COL_OK     = Adafruit_NeoPixel::Color(0, 220, 90);
const uint32_t COL_BORROW = Adafruit_NeoPixel::Color(0, 175, 255);
const uint32_t COL_ERR    = Adafruit_NeoPixel::Color(255, 25, 25);

// ============================================================================
// 4. STATE MACHINE LED INDEPENDEN PER ZONA (A1 & A2 BISA MENYALA BERSAMAAN)
// ============================================================================
enum ZoneMode {
  ZMODE_OFF = 0,
  ZMODE_SOLID,
  ZMODE_RAINBOW,
  ZMODE_HOLD_OFF,
  ZMODE_BLINK_RESTORE
};

struct ZoneRuntime {
  ZoneMode mode;
  uint32_t color;
  unsigned long phaseStartMs;
  unsigned long holdMs;
  // Untuk animasi blink -> restore (wrong_book / unknown)
  uint8_t blinkTotal;
  uint8_t blinkStep;
  bool blinkLit;
  uint32_t blinkColor;
  ZoneMode restoreMode;
  uint32_t restoreColor;
  // Memori warna pencarian terakhir per zona
  uint32_t lastSearchColor;
  bool lastSearchRainbow;
};

ZoneRuntime zoneRT[COMP_COUNT];
uint16_t rainbowHue = 0;
unsigned long lastRainbowMs = 0;

// Test strip penuh sementara (dipicu dari tombol Uji LED)
bool testModeActive = false;
uint8_t testStage = 0;
unsigned long testStageStartMs = 0;

void initZones() {
  for (int i = 0; i < COMP_COUNT; i++) {
    zoneRT[i].mode = ZMODE_OFF;
    zoneRT[i].color = COL_OFF;
    zoneRT[i].phaseStartMs = 0;
    zoneRT[i].holdMs = 0;
    zoneRT[i].blinkTotal = 0;
    zoneRT[i].blinkStep = 0;
    zoneRT[i].blinkLit = false;
    zoneRT[i].blinkColor = COL_ERR;
    zoneRT[i].restoreMode = ZMODE_OFF;
    zoneRT[i].restoreColor = COL_OFF;
    zoneRT[i].lastSearchColor = Adafruit_NeoPixel::Color(245, 158, 11);
    zoneRT[i].lastSearchRainbow = false;
  }
}

void renderAllZones() {
  strip.clear();

  if (testModeActive) {
    if (testStage == 0) {
      for (uint16_t i = 0; i < 5 && i < LED_COUNT; i++)
        strip.setPixelColor(i, Adafruit_NeoPixel::Color(245, 158, 11));
    } else if (testStage == 1) {
      for (uint16_t i = 5; i < 10 && i < LED_COUNT; i++)
        strip.setPixelColor(i, Adafruit_NeoPixel::Color(14, 165, 233));
    } else if (testStage == 2) {
      for (uint16_t i = 0; i < LED_COUNT; i++) {
        uint16_t hue = rainbowHue + (uint16_t)(i * 6500);
        strip.setPixelColor(i, strip.gamma32(strip.ColorHSV(hue, 255, 255)));
      }
    }
    strip.show();
    return;
  }

  for (int z = 0; z < COMP_COUNT; z++) {
    uint16_t start = COMP_ZONES[z].start;
    uint16_t end = start + COMP_ZONES[z].count;
    if (end > LED_COUNT) end = LED_COUNT;

    ZoneRuntime& rt = zoneRT[z];
    if (rt.mode == ZMODE_SOLID || rt.mode == ZMODE_HOLD_OFF) {
      for (uint16_t i = start; i < end; i++) {
        strip.setPixelColor(i, rt.color);
      }
    } else if (rt.mode == ZMODE_RAINBOW) {
      for (uint16_t i = start; i < end; i++) {
        uint16_t hue = rainbowHue + (uint16_t)((i - start) * 11000);
        strip.setPixelColor(i, strip.gamma32(strip.ColorHSV(hue, 255, 255)));
      }
    } else if (rt.mode == ZMODE_BLINK_RESTORE) {
      if (rt.blinkLit) {
        for (uint16_t i = start; i < end; i++) {
          strip.setPixelColor(i, rt.blinkColor);
        }
      }
    }
  }
  strip.show();
}

void updateLedAnimation() {
  unsigned long now = millis();
  bool dirty = false;

  if (testModeActive) {
    unsigned long elapsed = now - testStageStartMs;
    if (testStage == 0 && elapsed >= 900) {
      testStage = 1;
      testStageStartMs = now;
      dirty = true;
    } else if (testStage == 1 && elapsed >= 900) {
      testStage = 2;
      testStageStartMs = now;
      lastRainbowMs = now;
      dirty = true;
    } else if (testStage == 2) {
      if (elapsed >= 2000) {
        testModeActive = false;
        dirty = true;
      } else if (now - lastRainbowMs >= 25) {
        lastRainbowMs = now;
        rainbowHue += 520;
        dirty = true;
      }
    }
    if (dirty) renderAllZones();
    return;
  }

  bool anyRainbow = false;
  for (int z = 0; z < COMP_COUNT; z++) {
    ZoneRuntime& rt = zoneRT[z];
    if (rt.mode == ZMODE_RAINBOW) {
      anyRainbow = true;
    } else if (rt.mode == ZMODE_HOLD_OFF) {
      if (now - rt.phaseStartMs >= rt.holdMs) {
        rt.mode = ZMODE_OFF;
        rt.color = COL_OFF;
        dirty = true;
      }
    } else if (rt.mode == ZMODE_BLINK_RESTORE) {
      unsigned long dur = rt.blinkLit ? 180 : 120;
      if (now - rt.phaseStartMs >= dur) {
        rt.phaseStartMs = now;
        if (rt.blinkLit) {
          rt.blinkLit = false;
          dirty = true;
        } else {
          rt.blinkStep++;
          if (rt.blinkStep >= rt.blinkTotal) {
            rt.mode = rt.restoreMode;
            rt.color = rt.restoreColor;
            if (rt.mode == ZMODE_RAINBOW) anyRainbow = true;
            dirty = true;
          } else {
            rt.blinkLit = true;
            dirty = true;
          }
        }
      }
    }
  }

  if (anyRainbow && (now - lastRainbowMs >= 25)) {
    lastRainbowMs = now;
    rainbowHue += 520;
    dirty = true;
  }

  if (dirty) renderAllZones();
}

void ledClearAll() {
  testModeActive = false;
  for (int z = 0; z < COMP_COUNT; z++) {
    zoneRT[z].mode = ZMODE_OFF;
    zoneRT[z].color = COL_OFF;
  }
  renderAllZones();
}

void ledClearZone(int zIdx) {
  if (zIdx < 0 || zIdx >= COMP_COUNT) {
    ledClearAll();
    return;
  }
  testModeActive = false;
  zoneRT[zIdx].mode = ZMODE_OFF;
  zoneRT[zIdx].color = COL_OFF;
  renderAllZones();
}

int findZoneIndex(const String& comp) {
  for (int i = 0; i < COMP_COUNT; i++) {
    if (comp.equalsIgnoreCase(COMP_ZONES[i].comp)) return i;
  }
  return -1;
}

bool ownsReader(const String& readerName) {
  for (int i = 0; i < 2; i++) {
    if (readerName.equalsIgnoreCase(READER_NAMES[i])) return true;
  }
  return false;
}

void ledShowSearchZone(int zIdx, uint32_t col, bool isRainbow) {
  if (zIdx < 0 || zIdx >= COMP_COUNT) return;
  testModeActive = false;
  ZoneRuntime& rt = zoneRT[zIdx];
  rt.lastSearchColor = col;
  rt.lastSearchRainbow = isRainbow;
  rt.mode = isRainbow ? ZMODE_RAINBOW : ZMODE_SOLID;
  rt.color = col;
  if (isRainbow) lastRainbowMs = millis();
  renderAllZones();
}

void ledShowHoldThenOffZone(int zIdx, uint32_t col, unsigned long holdMs) {
  if (zIdx < 0 || zIdx >= COMP_COUNT) return;
  testModeActive = false;
  ZoneRuntime& rt = zoneRT[zIdx];
  rt.mode = ZMODE_HOLD_OFF;
  rt.color = col;
  rt.holdMs = holdMs;
  rt.phaseStartMs = millis();
  renderAllZones();
}

void ledShowWrongBookZone(int zIdx, uint32_t restoreCol, bool isRainbow) {
  if (zIdx < 0 || zIdx >= COMP_COUNT) return;
  testModeActive = false;
  ZoneRuntime& rt = zoneRT[zIdx];
  rt.mode = ZMODE_BLINK_RESTORE;
  rt.blinkTotal = 3;
  rt.blinkStep = 0;
  rt.blinkLit = true;
  rt.blinkColor = COL_ERR;
  rt.phaseStartMs = millis();
  rt.restoreMode = isRainbow ? ZMODE_RAINBOW : ZMODE_SOLID;
  rt.restoreColor = restoreCol;
  renderAllZones();
}

void ledShowUnknownZone(const String& readerName, int restoreZoneIdx, uint32_t restoreCol, bool isRainbow) {
  int rZone = -1;
  if (readerName.indexOf("A1") >= 0) rZone = 0;
  else if (readerName.indexOf("A2") >= 0) rZone = 1;
  if (rZone < 0) rZone = 0;

  testModeActive = false;
  ZoneRuntime& rt = zoneRT[rZone];
  rt.mode = ZMODE_BLINK_RESTORE;
  rt.blinkTotal = 2;
  rt.blinkStep = 0;
  rt.blinkLit = true;
  rt.blinkColor = COL_ERR;
  rt.phaseStartMs = millis();
  if (restoreZoneIdx == rZone) {
    rt.restoreMode = isRainbow ? ZMODE_RAINBOW : ZMODE_SOLID;
    rt.restoreColor = restoreCol;
  } else {
    rt.restoreMode = ZMODE_OFF;
    rt.restoreColor = COL_OFF;
  }
  renderAllZones();
}

void ledRunTest() {
  testModeActive = true;
  testStage = 0;
  testStageStartMs = millis();
  renderAllZones();
}

// ============================================================================
// 5. STATE MACHINE BUZZER (NON-BLOCKING, ACTIVE & PASSIVE)
// ============================================================================
struct BuzzerStep {
  bool on;
  uint16_t freqHz;
  unsigned long durMs;
};

const int MAX_BUZZ_STEPS = 8;
BuzzerStep buzzSteps[MAX_BUZZ_STEPS];
int buzzStepCount = 0;
int buzzStepIdx = 0;
unsigned long buzzStepStartMs = 0;
bool buzzAnimActive = false;

void setBuzzerOutput(bool on, uint16_t freqHz = 2400) {
  if (BUZZER_PASSIVE) {
    if (on) tone(PIN_BUZZER, freqHz);
    else noTone(PIN_BUZZER);
  } else {
    digitalWrite(PIN_BUZZER, on ? HIGH : LOW);
  }
}

void buzzerOff() {
  buzzAnimActive = false;
  setBuzzerOutput(false);
}

void startBuzzerSequence(const struct BuzzerStep* steps, int count) {
  if (count <= 0) return;
  if (count > MAX_BUZZ_STEPS) count = MAX_BUZZ_STEPS;
  for (int i = 0; i < count; i++) buzzSteps[i] = steps[i];
  buzzStepCount = count;
  buzzStepIdx = 0;
  buzzAnimActive = true;
  buzzStepStartMs = millis();
  setBuzzerOutput(buzzSteps[0].on, buzzSteps[0].freqHz);
}

void updateBuzzerAnimation() {
  if (!buzzAnimActive) return;
  if (millis() - buzzStepStartMs >= buzzSteps[buzzStepIdx].durMs) {
    buzzStepIdx++;
    if (buzzStepIdx >= buzzStepCount) { buzzerOff(); return; }
    buzzStepStartMs = millis();
    setBuzzerOutput(buzzSteps[buzzStepIdx].on, buzzSteps[buzzStepIdx].freqHz);
  }
}

void playBuzzerCue(const String& cue) {
  if (cue == "locate") {
    BuzzerStep s[] = { { true, 2200, 60 } };
    startBuzzerSequence(s, 1);
  } else if (cue == "verified") {
    BuzzerStep s[] = { { true, 2200, 80 }, { false, 0, 70 }, { true, 2800, 140 } };
    startBuzzerSequence(s, 3);
  } else if (cue == "ok") {
    BuzzerStep s[] = { { true, 2500, 120 } };
    startBuzzerSequence(s, 1);
  } else if (cue == "wrong_book") {
    BuzzerStep s[] = {
      { true, 1200, 140 }, { false, 0, 100 },
      { true, 1200, 140 }, { false, 0, 100 },
      { true, 900,  220 }
    };
    startBuzzerSequence(s, 5);
  } else if (cue == "unknown") {
    BuzzerStep s[] = { { true, 1400, 120 }, { false, 0, 100 }, { true, 1400, 120 } };
    startBuzzerSequence(s, 3);
  } else if (cue == "off") {
    buzzerOff();
  }
}

// ============================================================================
// 6. DUAL RFID RC522 (SHARED HSPI + MODE TAP ANTI-DOUBLE-TAP)
// ============================================================================
struct RfidTapState {
  String presentUid;
  unsigned long lastSeenMs = 0;
  String lastTriggerUid;
  unsigned long lastTriggerMs = 0;
};

RfidTapState rfidState[2];
unsigned long lastRfidPollMs = 0;
int nextReaderIdx = 0;

void initRfidReaders() {
  pinMode(PIN_RFID1_SS, OUTPUT);
  pinMode(PIN_RFID2_SS, OUTPUT);
  digitalWrite(PIN_RFID1_SS, HIGH);
  digitalWrite(PIN_RFID2_SS, HIGH);

  // Hardware reset RC522 #1 (RAK A) lewat D3; RC522 #2 (RAK B) RST di 3V (soft-reset)
  pinMode(PIN_RFID1_RST, OUTPUT);
  digitalWrite(PIN_RFID1_RST, LOW);
  delay(25);
  digitalWrite(PIN_RFID1_RST, HIGH);
  delay(50);

  SPI.begin();

  for (int i = 0; i < 2; i++) {
    rfidReaders[i].PCD_Init();
    delay(40);
    rfidReaders[i].PCD_SetAntennaGain(MFRC522::RxGain_max);
    rfidVersions[i] = rfidReaders[i].PCD_ReadRegister(MFRC522::VersionReg);
    bool ok = (rfidVersions[i] != 0x00 && rfidVersions[i] != 0xFF);
    Serial.printf("[RFID] %s -> VersionReg=0x%02X (%s)\n",
                  READER_NAMES[i], rfidVersions[i], ok ? "OK" : "TIDAK TERDETEKSI");
  }
}

String readReaderUid(MFRC522& rdr) {
  byte atqa[2];
  byte atqaSize = sizeof(atqa);
  MFRC522::StatusCode status = rdr.PICC_WakeupA(atqa, &atqaSize);
  if (status != MFRC522::STATUS_OK) return "";
  if (!rdr.PICC_ReadCardSerial()) return "";

  String uid = "";
  uid.reserve(rdr.uid.size * 2);
  for (byte i = 0; i < rdr.uid.size; i++) {
    if (rdr.uid.uidByte[i] < 0x10) uid += '0';
    uid += String(rdr.uid.uidByte[i], HEX);
  }
  uid.toUpperCase();

  rdr.PICC_HaltA();
  rdr.PCD_StopCrypto1();
  return uid;
}

void publishRfidTap(const char* readerName, const String& uid) {
#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonDocument doc;
#else
  StaticJsonDocument<256> doc;
#endif
  doc["node"]   = NODE_ID;
  doc["reader"] = readerName;
  doc["uid"]    = uid;
  doc["rssi"]   = WiFi.RSSI();

  char buf[256];
  serializeJson(doc, buf, sizeof(buf));
  Serial.printf("[RFID TAP] %s -> UID=%s | MQTT=%s\n", readerName, uid.c_str(), buf);

  if (mqtt.connected()) {
    mqtt.publish(topicRfid.c_str(), buf, false);
  } else {
    Serial.println("[RFID] MQTT belum terhubung, tap tidak terkirim.");
  }
}

void pollDualRfid() {
  unsigned long now = millis();
  if (now - lastRfidPollMs < RFID_POLL_INTERVAL_MS) return;
  lastRfidPollMs = now;

  int i = nextReaderIdx;
  nextReaderIdx = (nextReaderIdx + 1) % 2;

  if (rfidVersions[i] == 0x00 || rfidVersions[i] == 0xFF) return;

  String uid = readReaderUid(rfidReaders[i]);
  RfidTapState& st = rfidState[i];

  if (uid.length() > 0) {
    st.lastSeenMs = now;
    if (uid != st.presentUid) {
      bool cooldownPassed = (uid != st.lastTriggerUid) || (now - st.lastTriggerMs >= RFID_COOLDOWN_MS);
      if (cooldownPassed) {
        st.presentUid = uid;
        st.lastTriggerUid = uid;
        st.lastTriggerMs = now;
        publishRfidTap(READER_NAMES[i], uid);
      }
    }
  } else {
    if (st.presentUid.length() > 0 && (now - st.lastSeenMs >= RFID_RELEASE_MS)) {
      st.presentUid = "";
    }
  }
}

// ============================================================================
// 7. MQTT HANDLER & STATUS NODE
// ============================================================================
void publishOnlineStatus() {
#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonDocument doc;
#else
  StaticJsonDocument<512> doc;
#endif
  doc["node"]   = NODE_ID;
  doc["online"] = true;
  doc["ip"]     = WiFi.localIP().toString();
  doc["rssi"]   = WiFi.RSSI();
  doc["fw"]     = FW_VERSION;
  doc["buzzer"] = BUZZER_PASSIVE ? "passive" : "active";

#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonArray comps = doc["comps"].to<JsonArray>();
#else
  JsonArray comps = doc.createNestedArray("comps");
#endif
  for (int i = 0; i < COMP_COUNT; i++) comps.add(COMP_ZONES[i].comp);

#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonArray readers = doc["readers"].to<JsonArray>();
#else
  JsonArray readers = doc.createNestedArray("readers");
#endif
  for (int i = 0; i < 2; i++) {
#if ARDUINOJSON_VERSION_MAJOR >= 7
    JsonObject r = readers.add<JsonObject>();
#else
    JsonObject r = readers.createNestedObject();
#endif
    r["name"] = READER_NAMES[i];
    bool ok = (rfidVersions[i] != 0x00 && rfidVersions[i] != 0xFF);
    r["ok"] = ok;
    char verHex[8];
    snprintf(verHex, sizeof(verHex), "0x%02X", rfidVersions[i]);
    r["version"] = verHex;
  }

  char buf[512];
  serializeJson(doc, buf, sizeof(buf));
  mqtt.publish(topicStatus.c_str(), buf, true);
  Serial.printf("[MQTT] Status online dipublish: %s\n", buf);
}

void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (String(topic) != topicCmd) return;

#if ARDUINOJSON_VERSION_MAJOR >= 7
  JsonDocument doc;
#else
  StaticJsonDocument<512> doc;
#endif
  DeserializationError err = deserializeJson(doc, payload, length);
  if (err) {
    Serial.printf("[MQTT] JSON tidak valid: %s\n", err.c_str());
    return;
  }

  String targetNode = doc["node"] | "";
  if (targetNode.length() > 0 && targetNode != NODE_ID) return;

  String action = doc["action"] | "";
  String comp   = doc["comp"]   | "";
  String reader = doc["reader"] | "";
  String buzzer = doc["buzzer"] | "";
  unsigned long holdMs = doc["hold_ms"] | 1500;

  Serial.printf("[MQTT CMD] action=%s comp=%s reader=%s buzzer=%s\n",
                action.c_str(), comp.c_str(), reader.c_str(), buzzer.c_str());

  if (action == "clear") {
    if (comp.length() > 0) {
      int idx = findZoneIndex(comp);
      if (idx >= 0) ledClearZone(idx);
    } else {
      ledClearAll();
      buzzerOff();
    }
    return;
  }
  if (action == "test_led") { ledRunTest(); return; }
  if (action == "test_buzzer") { playBuzzerCue("verified"); return; }

  String effect = doc["effect"] | "";
  bool isRainbow = effect.equalsIgnoreCase("rainbow");
  bool hasRgb = (doc["rgb"].is<JsonArray>() && doc["rgb"].size() == 3);
  uint32_t parsedRgb = Adafruit_NeoPixel::Color(245, 158, 11);
  if (hasRgb) {
    uint8_t cr = doc["rgb"][0] | 245;
    uint8_t cg = doc["rgb"][1] | 158;
    uint8_t cb = doc["rgb"][2] | 11;
    parsedRgb = Adafruit_NeoPixel::Color(cr, cg, cb);
  }

  if (action == "search") {
    int idx = findZoneIndex(comp);
    if (idx >= 0) {
      uint32_t col = hasRgb ? parsedRgb : zoneRT[idx].lastSearchColor;
      ledShowSearchZone(idx, col, isRainbow);
      playBuzzerCue(buzzer.length() ? buzzer : "locate");
    }
    return;
  }

  if (action == "verified") {
    int idx = findZoneIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOffZone(idx, COL_OK, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "verified");
    }
    return;
  }

  if (action == "wrong_book") {
    int idx = findZoneIndex(comp);
    if (idx >= 0) {
      uint32_t col = hasRgb ? parsedRgb : zoneRT[idx].lastSearchColor;
      bool rbow = effect.length() ? isRainbow : zoneRT[idx].lastSearchRainbow;
      ledShowWrongBookZone(idx, col, rbow);
      playBuzzerCue(buzzer.length() ? buzzer : "wrong_book");
    }
    return;
  }

  if (action == "returned") {
    int idx = findZoneIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOffZone(idx, COL_OK, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "ok");
    }
    return;
  }

  if (action == "borrowed") {
    int idx = findZoneIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOffZone(idx, COL_BORROW, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "ok");
    }
    return;
  }

  if (action == "unknown") {
    if (ownsReader(reader)) {
      String restoreComp = doc["restore_comp"] | "";
      int restoreIdx = restoreComp.length() ? findZoneIndex(restoreComp) : -1;
      uint32_t col = hasRgb ? parsedRgb : ((restoreIdx >= 0) ? zoneRT[restoreIdx].lastSearchColor : COL_OFF);
      bool rbow = effect.length() ? isRainbow : ((restoreIdx >= 0) ? zoneRT[restoreIdx].lastSearchRainbow : false);
      ledShowUnknownZone(reader, restoreIdx, col, rbow);
      playBuzzerCue(buzzer.length() ? buzzer : "unknown");
    }
    return;
  }
}

// ============================================================================
// 8. KONEKSI MULTI-WIFI + AUTO-DISCOVERY IP RASPBERRY PI (UDP PORT 18830)
// ============================================================================
WiFiUDP discoveryUdp;
int curProfileIdx = 0;
unsigned long wifiAttemptStartMs = 0;
bool wifiConnecting = false;
bool wifiWasConnected = false;
unsigned long lastMqttAttemptMs = 0;
uint8_t mqttFailCount = 0;
String activeMqttHost = "";
uint16_t activeMqttPort = 1883;
bool discoveryTriedThisWifi = false;

bool discoverMqttBroker() {
  if (WiFi.status() != WL_CONNECTED) return false;
  Serial.println("[DISCOVERY] Mencari IP terbaru Raspberry Pi 5 lewat UDP broadcast...");

  discoveryUdp.stop();
  if (!discoveryUdp.begin(0)) return false;

  const char* req = "LIBRA_DISCOVER";
  // Kirim ke global broadcast + subnet broadcast agar tembus hotspot maupun router
  IPAddress globalBcast(255, 255, 255, 255);
  IPAddress ip = WiFi.localIP();
  IPAddress mask = WiFi.subnetMask();
  IPAddress subBcast(
    (ip[0] & mask[0]) | (~mask[0] & 0xFF),
    (ip[1] & mask[1]) | (~mask[1] & 0xFF),
    (ip[2] & mask[2]) | (~mask[2] & 0xFF),
    (ip[3] & mask[3]) | (~mask[3] & 0xFF)
  );

  for (int attempt = 0; attempt < 2; attempt++) {
    discoveryUdp.beginPacket(globalBcast, DISCOVERY_UDP_PORT);
    discoveryUdp.write((const uint8_t*)req, strlen(req));
    discoveryUdp.endPacket();

    discoveryUdp.beginPacket(subBcast, DISCOVERY_UDP_PORT);
    discoveryUdp.write((const uint8_t*)req, strlen(req));
    discoveryUdp.endPacket();

    unsigned long t0 = millis();
    while (millis() - t0 < 500) {
      int pktLen = discoveryUdp.parsePacket();
      if (pktLen > 0) {
        char buf[160];
        int n = discoveryUdp.read(buf, sizeof(buf) - 1);
        if (n > 0) {
          buf[n] = '\0';
          if (strstr(buf, "libra-mqtt") != nullptr) {
            IPAddress piIp = discoveryUdp.remoteIP();
            activeMqttHost = piIp.toString();
            activeMqttPort = 1883;
#if ARDUINOJSON_VERSION_MAJOR >= 7
            JsonDocument d;
#else
            StaticJsonDocument<160> d;
#endif
            if (!deserializeJson(d, buf)) {
              activeMqttPort = d["port"] | 1883;
            }
            discoveryUdp.stop();
            Serial.printf("[DISCOVERY] Raspberry Pi 5 ditemukan otomatis di %s:%u!\n",
                          activeMqttHost.c_str(), activeMqttPort);
            return true;
          }
        }
      }
      yield();
    }
  }

  discoveryUdp.stop();
  Serial.println("[DISCOVERY] UDP tidak dibalas, cek IP Pi 5 lewat Tailscale Funnel HTTPS...");

  // Lapis 2: Tanya langsung IP lokal terbaru Pi 5 lewat URL publik Funnel (tembus hotspot Android!)
  if (strlen(FUNNEL_HW_URL) > 0) {
    BearSSL::WiFiClientSecure secClient;
    secClient.setInsecure();
    secClient.setBufferSizes(1024, 512);
    HTTPClient http;
    http.setTimeout(4500);
    if (http.begin(secClient, FUNNEL_HW_URL)) {
      int code = http.GET();
      if (code == 200) {
        String body = http.getString();
#if ARDUINOJSON_VERSION_MAJOR >= 7
        JsonDocument d;
#else
        StaticJsonDocument<768> d;
#endif
        if (!deserializeJson(d, body)) {
          String piLan = d["server"]["lan_ip"] | "";
          String piWifi = d["server"]["wifi"] | "";
          if (piLan.length() >= 7 && piLan != "-") {
            activeMqttHost = piLan;
            activeMqttPort = 1883;
            http.end();
            Serial.printf("[DISCOVERY] IP terbaru Pi 5 dari Funnel: %s (WiFi Pi: %s)\n",
                          activeMqttHost.c_str(), piWifi.c_str());
            return true;
          }
        }
      }
      http.end();
    }
  }

  Serial.println("[DISCOVERY] Memakai IP fallback profil.");
  return false;
}

void startWifiProfile(int idx) {
  curProfileIdx = idx % NET_PROFILE_COUNT;
  const NetProfile& p = NET_PROFILES[curProfileIdx];
  mqtt.disconnect();
  WiFi.disconnect(false);
  WiFi.mode(WIFI_STA);
  activeMqttHost = p.mqttHost;
  activeMqttPort = p.mqttPort;
  discoveryTriedThisWifi = false;
  mqtt.setServer(activeMqttHost.c_str(), activeMqttPort);
  Serial.printf("[WiFi] Auto-Switch -> profil #%d: SSID='%s' | Fallback MQTT=%s:%u ...\n",
                curProfileIdx + 1, p.ssid, p.mqttHost, p.mqttPort);
  WiFi.begin(p.ssid, p.pass);
  wifiAttemptStartMs = millis();
  wifiConnecting = true;
  wifiWasConnected = false;
  mqttFailCount = 0;
}

void ensureWifiConnected() {
  if (WiFi.status() == WL_CONNECTED) {
    if (!wifiWasConnected) {
      wifiWasConnected = true;
      wifiConnecting = false;
      discoveryTriedThisWifi = false;
      const NetProfile& p = NET_PROFILES[curProfileIdx];
      Serial.printf("[WiFi] Terhubung ke '%s'! IP=%s RSSI=%d dBm\n",
                    p.ssid, WiFi.localIP().toString().c_str(), WiFi.RSSI());
      lastMqttAttemptMs = 0; // langsung cari IP Pi & konek MQTT
    }
    return;
  }

  unsigned long now = millis();
  if (wifiWasConnected) {
    wifiWasConnected = false;
    Serial.println("[WiFi] Koneksi terputus, mencoba hubung ulang...");
    startWifiProfile(curProfileIdx);
    return;
  }

  if (!wifiConnecting) {
    startWifiProfile(curProfileIdx);
    return;
  }

  // Jika 10 detik belum berhasil konek WiFi, otomatis pindah ke profil WiFi berikutnya!
  if (now - wifiAttemptStartMs >= 10000) {
    Serial.printf("[WiFi] Timeout '%s' (10 dtk), pindah ke WiFi berikutnya...\n",
                  NET_PROFILES[curProfileIdx].ssid);
    startWifiProfile((curProfileIdx + 1) % NET_PROFILE_COUNT);
  }
}

void ensureMqttConnected() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (mqtt.connected()) return;

  unsigned long now = millis();
  if (lastMqttAttemptMs != 0 && (now - lastMqttAttemptMs < 3000)) return;
  lastMqttAttemptMs = now;

  const NetProfile& p = NET_PROFILES[curProfileIdx];
  // Coba cari IP terbaru Raspberry Pi secara otomatis via UDP sebelum konek MQTT!
  if (!discoveryTriedThisWifi || mqttFailCount == 1) {
    discoveryTriedThisWifi = true;
    if (!discoverMqttBroker()) {
      activeMqttHost = p.mqttHost;
      activeMqttPort = p.mqttPort;
    }
  }

  mqtt.setServer(activeMqttHost.c_str(), activeMqttPort);
  String lwtPayload = String("{\"node\":\"") + NODE_ID + "\",\"online\":false}";
  Serial.printf("[MQTT] Menghubungkan ke %s:%u (via '%s') sebagai %s ...\n",
                activeMqttHost.c_str(), activeMqttPort, p.ssid, NODE_ID);

  bool ok;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(NODE_ID, MQTT_USER, MQTT_PASS,
                      topicStatus.c_str(), 1, true, lwtPayload.c_str());
  } else {
    ok = mqtt.connect(NODE_ID,
                      topicStatus.c_str(), 1, true, lwtPayload.c_str());
  }

  if (ok) {
    mqttFailCount = 0;
    Serial.println("[MQTT] Terhubung!");
    mqtt.subscribe(topicCmd.c_str(), 1);
    publishOnlineStatus();
    playBuzzerCue("locate");
  } else {
    mqttFailCount++;
    Serial.printf("[MQTT] Gagal konek (%u/3, state=%d)...\n", mqttFailCount, mqtt.state());
    // Jika 3x gagal konek ke broker MQTT di WiFi ini, pindah ke WiFi & broker profil lainnya!
    if (mqttFailCount >= 3 && NET_PROFILE_COUNT > 1) {
      Serial.println("[MQTT] Broker tidak merespons di WiFi ini -> Auto-Switch ke profil berikutnya!");
      startWifiProfile((curProfileIdx + 1) % NET_PROFILE_COUNT);
    }
  }
}

// ============================================================================
// 9. PERINTAH DIAGNOSTIK SERIAL MONITOR (115200 BAUD)
// ============================================================================
void handleSerialCommands() {
  if (!Serial.available()) return;
  String cmd = Serial.readStringUntil('\n');
  cmd.trim();
  cmd.toLowerCase();
  if (cmd.length() == 0) return;

  if (cmd == "test_led") {
    Serial.println("[TEST] Menjalankan uji LED D1..D6...");
    ledRunTest();
  } else if (cmd == "test_buzzer") {
    Serial.println("[TEST] Menjalankan uji Buzzer...");
    playBuzzerCue("verified");
  } else if (cmd == "clear") {
    ledClearAll(); buzzerOff();
    Serial.println("[TEST] LED & Buzzer dimatikan.");
  } else if (cmd == "rescan") {
    initRfidReaders();
    if (mqtt.connected()) publishOnlineStatus();
  } else if (cmd == "status") {
    const NetProfile& p = NET_PROFILES[curProfileIdx];
    Serial.printf("[STATUS] Node=%s | Profil='%s' | MQTT=%s:%u (%s) | WiFi=%s (%s) | RC522 A=0x%02X B=0x%02X\n",
                  NODE_ID,
                  p.ssid, activeMqttHost.c_str(), activeMqttPort,
                  mqtt.connected() ? "OK" : "OFF",
                  WiFi.status() == WL_CONNECTED ? "OK" : "OFF",
                  WiFi.localIP().toString().c_str(),
                  rfidVersions[0], rfidVersions[1]);
  } else {
    Serial.println("[HELP] Perintah Serial: test_led | test_buzzer | clear | rescan | status");
  }
}

// ============================================================================
// 10. SETUP & LOOP UTAMA
// ============================================================================
void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("\n==========================================");
  Serial.printf("LIBRA-TWIN v%s · ESP8266 Edge Controller\n", FW_VERSION);
  Serial.println("==========================================");

  topicCmd    = String(TOPIC_PREFIX) + "/cmd";
  topicRfid   = String(TOPIC_PREFIX) + "/rfid";
  topicStatus = String(TOPIC_PREFIX) + "/status/" + NODE_ID;

  pinMode(PIN_BUZZER, OUTPUT);
  buzzerOff();

  strip.begin();
  strip.setBrightness(LED_BRIGHTNESS);
  initZones();
  ledClearAll();

  initRfidReaders();

  mqtt.setServer(NET_PROFILES[0].mqttHost, NET_PROFILES[0].mqttPort);
  mqtt.setBufferSize(512);
  mqtt.setKeepAlive(20);
  mqtt.setCallback(onMqttMessage);

  startWifiProfile(0);
  Serial.println("[INFO] Ketik 'test_led', 'test_buzzer', 'status', atau 'rescan' di Serial Monitor.");
}

void loop() {
  ensureWifiConnected();
  ensureMqttConnected();

  if (mqtt.connected()) {
    mqtt.loop();
  }

  pollDualRfid();
  updateLedAnimation();
  updateBuzzerAnimation();
  handleSerialCommands();
  yield();
}
