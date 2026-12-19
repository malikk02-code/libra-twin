/*
 * ============================================================================
 * LIBRA-TWIN v3 — Firmware ESP32 DevKitC V4 (MQTT + Dual RFID + WS2812B + Buzzer)
 * ============================================================================
 * Arsitektur:
 *   - Raspberry Pi 5 : Server (FastAPI + WebSocket UI + SQLite + Mosquitto MQTT)
 *   - ESP32 DevKitC  : Edge Controller (LED WS2812B, Dual RC522 SPI, Buzzer)
 *
 * Pinout Hardware (sesuai Proposal Bab III Tabel 3.1 + Buzzer GPIO25):
 *   [Shared SPI Bus - VSPI]
 *     SCK   = GPIO18 -> SCK RC522 #1 & #2
 *     MISO  = GPIO19 -> MISO RC522 #1 & #2
 *     MOSI  = GPIO23 -> MOSI RC522 #1 & #2
 *   [Dual RFID RC522 - 3.3V]
 *     RAK A (Reader 1) : SDA/SS = GPIO16, RST = GPIO22
 *     RAK B (Reader 2) : SDA/SS = GPIO21, RST = GPIO17
 *   [LED WS2812B - 6 LED D1..D6, Metode Diode-Drop 1N4007 + C5 100uF + R 330 ohm]
 *     DATA  = GPIO27 -> R 330 ohm -> DIN D1 -> ... -> D6
 *     VDD D1 = 5V -> Anoda 1N4007 -> Katoda (~4.3V) -> VDD D1 (+ C5 100uF ke GND)
 *     VDD D2..D6 = 5V langsung
 *   [Buzzer]
 *     Positif (+) = GPIO25
 *     Negatif (-) = GND
 *
 * Library wajib di Arduino IDE (Library Manager):
 *   1. PubSubClient        (by Nick O'Leary)
 *   2. ArduinoJson         (by Benoit Blanchon, v6 atau v7)
 *   3. MFRC522             (by GithubCommunity)
 *   4. Adafruit NeoPixel   (by Adafruit)
 *
 * Cara tambah rak baru (multi-ESP32):
 *   Cukup ubah NODE_ID, COMPARTMENTS[], SHELF_MAP[], dan READER_NAMES[]
 *   di bagian KONFIGURASI NODE di bawah—kode server Raspberry Pi tidak perlu diubah!
 * ============================================================================
 */

#include <Arduino.h>
#include <SPI.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <MFRC522.h>
#include <Adafruit_NeoPixel.h>

// ============================================================================
// 1. KONFIGURASI WIFI & MQTT (WAJIB SESUAIKAN)
// ============================================================================
const char* WIFI_SSID   = "NAMA_WIFI_ATAU_HOTSPOT";   // Ganti dengan SSID WiFi / Hotspot HP
const char* WIFI_PASS   = "PASSWORD_WIFI";            // Ganti dengan password WiFi
const char* MQTT_HOST   = "192.168.1.33";             // Ganti dengan IP Raspberry Pi (di jaringan yg sama!)
const uint16_t MQTT_PORT = 1883;
const char* MQTT_USER   = "";                         // Kosongkan jika Mosquitto allow_anonymous
const char* MQTT_PASS   = "";

// ============================================================================
// 2. KONFIGURASI NODE & PEMETAAN RAK (MUDAH DIPERLUAS UNTUK MULTI-ESP32)
// ============================================================================
const char* NODE_ID      = "esp32-rak-ab";            // Unik per ESP32 (mis. "esp32-rak-cd" utk node 2)
const char* TOPIC_PREFIX = "libra";
const char* FW_VERSION   = "3.0.0";

// Pinout sesuai Proposal + Buzzer GPIO25
#define PIN_SPI_SCK     18
#define PIN_SPI_MISO    19
#define PIN_SPI_MOSI    23

#define PIN_RFID1_SS    16  // SDA RC522 #1 (RAK A)
#define PIN_RFID1_RST   22  // RST RC522 #1 (RAK A)
#define PIN_RFID2_SS    21  // SDA RC522 #2 (RAK B)
#define PIN_RFID2_RST   17  // RST RC522 #2 (RAK B)

#define PIN_LED_DATA    27  // GPIO27 -> R 330 ohm -> DIN D1
#define LED_COUNT        6  // D1..D6
#define LED_BRIGHTNESS 165  // ~65% (0-255) agar aman untuk suplai Micro-USB 5V 3A

#define PIN_BUZZER      25  // GPIO25 -> Buzzer (+)
#define BUZZER_PASSIVE false // Ubah ke true jika buzzer Anda tipe PASIF (butuh nada PWM/tone)

// Pemetaan indeks LED (0..LED_COUNT-1) -> kode kompartemen rak
const char* COMPARTMENTS[LED_COUNT] = {
  "A1", // D1 (index 0)
  "A2", // D2 (index 1)
  "B1", // D3 (index 2)
  "B2", // D4 (index 3)
  "C1", // D5 (index 4)
  "C2"  // D6 (index 5)
};

// Nama pembaca RFID pada node ini
const char* READER_NAMES[2] = { "RAK A", "RAK B" };

// Konfigurasi Mode Tap Anti-Double-Tap (ms)
const unsigned long RFID_POLL_INTERVAL_MS = 40;
const unsigned long RFID_RELEASE_MS       = 600;   // Kartu harus dijauhkan > 0.6 dtk
const unsigned long RFID_COOLDOWN_MS      = 2000;  // Jeda minimal trigger UID sama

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

// Warna dasar LED
const uint32_t COL_OFF    = Adafruit_NeoPixel::Color(0, 0, 0);
const uint32_t COL_SEARCH = Adafruit_NeoPixel::Color(255, 165, 0); // Kuning/Amber: dicari
const uint32_t COL_OK     = Adafruit_NeoPixel::Color(0, 220, 90);  // Hijau: terverifikasi/kembali
const uint32_t COL_BORROW = Adafruit_NeoPixel::Color(0, 175, 255); // Biru/Cyan: pinjam langsung
const uint32_t COL_ERR    = Adafruit_NeoPixel::Color(255, 25, 25); // Merah: salah buku/tak dikenal

// ============================================================================
// 4. STATE MACHINE LED (NON-BLOCKING)
// ============================================================================
struct LedStep {
  uint8_t mask;        // Bitmask LED (bit 0 = D1 .. bit 5 = D6)
  uint32_t color;
  unsigned long durMs; // 0 = tahan permanen sampai perintah baru
};

const int MAX_LED_STEPS = 16;
LedStep ledSteps[MAX_LED_STEPS];
int ledStepCount = 0;
int ledStepIdx = 0;
unsigned long ledStepStartMs = 0;
bool ledAnimActive = false;

void applyLedMask(uint8_t mask, uint32_t color) {
  strip.clear();
  for (int i = 0; i < LED_COUNT; i++) {
    if (mask & (1 << i)) {
      strip.setPixelColor(i, color);
    }
  }
  strip.show();
}

void startLedSequence(const struct LedStep* steps, int count) {
  if (count <= 0) return;
  if (count > MAX_LED_STEPS) count = MAX_LED_STEPS;
  for (int i = 0; i < count; i++) {
    ledSteps[i] = steps[i];
  }
  ledStepCount = count;
  ledStepIdx = 0;
  ledAnimActive = true;
  ledStepStartMs = millis();
  applyLedMask(ledSteps[0].mask, ledSteps[0].color);
  if (ledSteps[0].durMs == 0) {
    ledAnimActive = false;
  }
}

void updateLedAnimation() {
  if (!ledAnimActive) return;
  unsigned long now = millis();
  if (now - ledStepStartMs >= ledSteps[ledStepIdx].durMs) {
    ledStepIdx++;
    if (ledStepIdx >= ledStepCount) {
      ledAnimActive = false;
      return;
    }
    ledStepStartMs = now;
    applyLedMask(ledSteps[ledStepIdx].mask, ledSteps[ledStepIdx].color);
    if (ledSteps[ledStepIdx].durMs == 0) {
      ledAnimActive = false;
    }
  }
}

void ledClear() {
  ledAnimActive = false;
  strip.clear();
  strip.show();
}

int findCompIndex(const String& comp) {
  for (int i = 0; i < LED_COUNT; i++) {
    if (comp.equalsIgnoreCase(COMPARTMENTS[i])) {
      return i;
    }
  }
  return -1;
}

uint8_t getShelfMask(const String& readerName) {
  // Ekstrak huruf rak dari "RAK A" -> 'A', lalu cari semua kompartemen yang diawali huruf itu
  String r = readerName;
  r.trim();
  r.toUpperCase();
  char shelfChar = 0;
  if (r.startsWith("RAK ") && r.length() >= 5) {
    shelfChar = r.charAt(4);
  } else if (r.length() >= 1) {
    shelfChar = r.charAt(0);
  }
  uint8_t mask = 0;
  for (int i = 0; i < LED_COUNT; i++) {
    if (COMPARTMENTS[i][0] == shelfChar) {
      mask |= (1 << i);
    }
  }
  return mask;
}

bool ownsReader(const String& readerName) {
  for (int i = 0; i < 2; i++) {
    if (readerName.equalsIgnoreCase(READER_NAMES[i])) return true;
  }
  return false;
}

void ledShowSearch(int idx) {
  LedStep seq[] = { { (uint8_t)(1 << idx), COL_SEARCH, 0 } };
  startLedSequence(seq, 1);
}

void ledShowHoldThenOff(int idx, uint32_t col, unsigned long holdMs) {
  LedStep seq[] = {
    { (uint8_t)(1 << idx), col, holdMs },
    { 0, COL_OFF, 0 }
  };
  startLedSequence(seq, 2);
}

void ledShowWrongBook(int idx) {
  uint8_t m = (uint8_t)(1 << idx);
  LedStep seq[] = {
    { m, COL_ERR, 180 }, { 0, COL_OFF, 120 },
    { m, COL_ERR, 180 }, { 0, COL_OFF, 120 },
    { m, COL_ERR, 180 }, { 0, COL_OFF, 120 },
    { m, COL_SEARCH, 0 }
  };
  startLedSequence(seq, 7);
}

void ledShowUnknown(uint8_t shelfMask, int restoreIdx) {
  uint8_t finalMask = (restoreIdx >= 0) ? (uint8_t)(1 << restoreIdx) : 0;
  uint32_t finalCol = (restoreIdx >= 0) ? COL_SEARCH : COL_OFF;
  LedStep seq[] = {
    { shelfMask, COL_ERR, 180 }, { 0, COL_OFF, 120 },
    { shelfMask, COL_ERR, 180 }, { 0, COL_OFF, 120 },
    { finalMask, finalCol, 0 }
  };
  startLedSequence(seq, 5);
}

void ledRunTest() {
  LedStep seq[10];
  int n = 0;
  for (int i = 0; i < LED_COUNT && n < 8; i++) {
    seq[n++] = { (uint8_t)(1 << i), COL_SEARCH, 350 };
  }
  uint8_t allMask = (uint8_t)((1 << LED_COUNT) - 1);
  seq[n++] = { allMask, COL_OK, 700 };
  seq[n++] = { 0, COL_OFF, 0 };
  startLedSequence(seq, n);
}

// ============================================================================
// 5. STATE MACHINE BUZZER (NON-BLOCKING, SUPPORT ACTIVE & PASSIVE)
// ============================================================================
struct BuzzerStep {
  bool on;
  uint16_t freqHz;     // Dipakai hanya jika BUZZER_PASSIVE == true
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
    if (on) {
      tone(PIN_BUZZER, freqHz);
    } else {
      noTone(PIN_BUZZER);
    }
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
  for (int i = 0; i < count; i++) {
    buzzSteps[i] = steps[i];
  }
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
    if (buzzStepIdx >= buzzStepCount) {
      buzzerOff();
      return;
    }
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
// 6. DUAL RFID RC522 (SHARED SPI + MODE TAP ANTI-DOUBLE-TAP)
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
  // Pastikan kedua Chip Select HIGH sebelum inisialisasi SPI bersama
  pinMode(PIN_RFID1_SS, OUTPUT);
  pinMode(PIN_RFID2_SS, OUTPUT);
  digitalWrite(PIN_RFID1_SS, HIGH);
  digitalWrite(PIN_RFID2_SS, HIGH);

  SPI.begin(PIN_SPI_SCK, PIN_SPI_MISO, PIN_SPI_MOSI);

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
  // WUPA membangunkan kartu baik dalam state IDLE maupun HALT
  MFRC522::StatusCode status = rdr.PICC_WakeupA(atqa, &atqaSize);
  if (status != MFRC522::STATUS_OK) {
    return "";
  }
  if (!rdr.PICC_ReadCardSerial()) {
    return "";
  }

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
    Serial.println("[RFID] Peringatan: MQTT belum terhubung, tap tidak terkirim ke server.");
  }
}

void pollDualRfid() {
  unsigned long now = millis();
  if (now - lastRfidPollMs < RFID_POLL_INTERVAL_MS) return;
  lastRfidPollMs = now;

  int i = nextReaderIdx;
  nextReaderIdx = (nextReaderIdx + 1) % 2;

  // Skip reader jika chip tidak terdeteksi saat boot agar bus tidak lambat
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
// 7. MQTT HANDLER (PERINTAH DARI RASPBERRY PI) & STATUS NODE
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
  for (int i = 0; i < LED_COUNT; i++) {
    comps.add(COMPARTMENTS[i]);
  }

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
  mqtt.publish(topicStatus.c_str(), buf, true); // retained = true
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
  if (targetNode.length() > 0 && targetNode != NODE_ID) {
    return; // Perintah khusus untuk node lain
  }

  String action = doc["action"] | "";
  String comp   = doc["comp"]   | "";
  String reader = doc["reader"] | "";
  String buzzer = doc["buzzer"] | "";
  unsigned long holdMs = doc["hold_ms"] | 1500;

  Serial.printf("[MQTT CMD] action=%s comp=%s reader=%s buzzer=%s\n",
                action.c_str(), comp.c_str(), reader.c_str(), buzzer.c_str());

  if (action == "clear") {
    ledClear();
    buzzerOff();
    return;
  }

  if (action == "test_led") {
    ledRunTest();
    return;
  }

  if (action == "test_buzzer") {
    playBuzzerCue("verified");
    return;
  }

  if (action == "search") {
    int idx = findCompIndex(comp);
    if (idx >= 0) {
      ledShowSearch(idx);
      playBuzzerCue(buzzer.length() ? buzzer : "locate");
    } else {
      // Kompartemen milik node ESP32 lain -> padamkan LED di node ini
      ledClear();
    }
    return;
  }

  if (action == "verified") {
    int idx = findCompIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOff(idx, COL_OK, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "verified");
    } else {
      ledClear();
    }
    return;
  }

  if (action == "wrong_book") {
    int idx = findCompIndex(comp);
    if (idx >= 0) {
      ledShowWrongBook(idx);
      playBuzzerCue(buzzer.length() ? buzzer : "wrong_book");
    }
    return;
  }

  if (action == "returned") {
    int idx = findCompIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOff(idx, COL_OK, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "ok");
    }
    return;
  }

  if (action == "borrowed") {
    int idx = findCompIndex(comp);
    if (idx >= 0) {
      ledShowHoldThenOff(idx, COL_BORROW, holdMs);
      playBuzzerCue(buzzer.length() ? buzzer : "ok");
    }
    return;
  }

  if (action == "unknown") {
    if (ownsReader(reader)) {
      String restoreComp = doc["restore_comp"] | "";
      int restoreIdx = restoreComp.length() ? findCompIndex(restoreComp) : -1;
      uint8_t mask = getShelfMask(reader);
      if (mask == 0) mask = (uint8_t)((1 << LED_COUNT) - 1);
      ledShowUnknown(mask, restoreIdx);
      playBuzzerCue(buzzer.length() ? buzzer : "unknown");
    }
    return;
  }
}

// ============================================================================
// 8. KONEKSI WIFI & MQTT AUTO-RECONNECT
// ============================================================================
unsigned long lastWifiAttemptMs = 0;
unsigned long lastMqttAttemptMs = 0;

void ensureWifiConnected() {
  if (WiFi.status() == WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - lastWifiAttemptMs < 5000) return;
  lastWifiAttemptMs = now;

  Serial.printf("[WiFi] Menghubungkan ke %s ...\n", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
}

void ensureMqttConnected() {
  if (WiFi.status() != WL_CONNECTED) return;
  if (mqtt.connected()) return;

  unsigned long now = millis();
  if (now - lastMqttAttemptMs < 3000) return;
  lastMqttAttemptMs = now;

  String lwtPayload = String("{\"node\":\"") + NODE_ID + "\",\"online\":false}";
  Serial.printf("[MQTT] Menghubungkan ke %s:%u sebagai %s ...\n", MQTT_HOST, MQTT_PORT, NODE_ID);

  bool ok;
  if (strlen(MQTT_USER) > 0) {
    ok = mqtt.connect(NODE_ID, MQTT_USER, MQTT_PASS,
                      topicStatus.c_str(), 1, true, lwtPayload.c_str());
  } else {
    ok = mqtt.connect(NODE_ID,
                      topicStatus.c_str(), 1, true, lwtPayload.c_str());
  }

  if (ok) {
    Serial.println("[MQTT] Terhubung!");
    mqtt.subscribe(topicCmd.c_str(), 1);
    publishOnlineStatus();
    playBuzzerCue("locate");
  } else {
    Serial.printf("[MQTT] Gagal konek (state=%d), coba lagi dalam 3 dtk...\n", mqtt.state());
  }
}

// ============================================================================
// 9. PERINTAH DIAGNOSTIK VIA SERIAL MONITOR (115200 BAUD)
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
    ledClear();
    buzzerOff();
    Serial.println("[TEST] LED & Buzzer dimatikan.");
  } else if (cmd == "rescan") {
    initRfidReaders();
    if (mqtt.connected()) publishOnlineStatus();
  } else if (cmd == "status") {
    Serial.printf("[STATUS] Node=%s | WiFi=%s (%s) | MQTT=%s | RC522 A=0x%02X B=0x%02X\n",
                  NODE_ID,
                  WiFi.status() == WL_CONNECTED ? "OK" : "OFF",
                  WiFi.localIP().toString().c_str(),
                  mqtt.connected() ? "OK" : "OFF",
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
  Serial.printf("LIBRA-TWIN v%s · ESP32 Edge Controller\n", FW_VERSION);
  Serial.println("==========================================");

  topicCmd    = String(TOPIC_PREFIX) + "/cmd";
  topicRfid   = String(TOPIC_PREFIX) + "/rfid";
  topicStatus = String(TOPIC_PREFIX) + "/status/" + NODE_ID;

  // Init Buzzer
  pinMode(PIN_BUZZER, OUTPUT);
  buzzerOff();

  // Init LED WS2812B
  strip.begin();
  strip.setBrightness(LED_BRIGHTNESS);
  ledClear();

  // Init Dual RFID RC522
  initRfidReaders();

  // Init MQTT
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setKeepAlive(20);
  mqtt.setCallback(onMqttMessage);

  // Mulai koneksi WiFi
  ensureWifiConnected();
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
}
