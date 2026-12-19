# LIBRA-TWIN v3 — Firmware ESP32 DevKitC V4 (MQTT)

Firmware edge controller untuk **ESP32 DevKitC V4** yang terhubung ke server **Raspberry Pi 5** melalui **MQTT (Mosquitto)**.

## 1. Wiring Pinout ESP32 DevKitC V4

### A. Dual RFID RC522 (Shared SPI Bus — 3.3V)
| Pin RC522 | RC522 #1 (RAK A) | RC522 #2 (RAK B) | Pin ESP32 |
| :--- | :--- | :--- | :--- |
| `3.3V` | Gabung | Gabung | `3V3` |
| `GND` | Gabung | Gabung | `GND` |
| `SCK` | Gabung | Gabung | `GPIO18` |
| `MOSI` | Gabung | Gabung | `GPIO23` |
| `MISO` | Gabung | Gabung | `GPIO19` |
| `SDA (SS)` | `GPIO16` | `GPIO21` | Terpisah |
| `RST` | `GPIO22` | `GPIO17` | Terpisah |

### B. 6× LED WS2812B (D1–D6) + Metode Diode-Drop
| Jalur | Koneksi |
| :--- | :--- |
| Data LED | `GPIO27` → Resistor `330 Ω` → `DIN` D1 → `DOUT` ke `DIN` berikutnya s/d D6 |
| VDD D1 | Pin `5V` ESP32 → Anoda `1N4007` (tanpa gelang) → Katoda (gelang perak) → `VDD` D1 (≈ 4,3V) |
| Kapasitor `C5 100 µF` | Kaki `(+)` ke `VDD` D1 (setelah katoda dioda), kaki `(-)` ke `GND` |
| VDD D2–D6 | Pin `5V` ESP32 langsung ke `VDD` D2–D6 |
| Common Ground | Semua `GND` (ESP32, RC522 #1/#2, LED D1–D6, C5 `(-)`, Buzzer `(-)`) terhubung bersama |

### C. Buzzer
| Pin Buzzer | Pin ESP32 |
| :--- | :--- |
| Positif `(+)` | `GPIO25` |
| Negatif `(-)` | `GND` |

*(Jika buzzer ternyata tipe **Pasif** dan tidak bunyi saat DC HIGH, ubah `#define BUZZER_PASSIVE false` menjadi `true` di baris 65 `libra_twin_esp32.ino`.)*

## 2. Library Arduino IDE yang Perlu Diinstall
Buka **Sketch → Include Library → Manage Libraries…** lalu install:
1. **PubSubClient** (by Nick O'Leary)
2. **ArduinoJson** (by Benoit Blanchon — mendukung v6 maupun v7)
3. **MFRC522** (by GithubCommunity)
4. **Adafruit NeoPixel** (by Adafruit)

Pilih board: **ESP32 Dev Module** (dari *esp32 by Espressif Systems*).

## 3. Pengaturan Sebelum Upload
Edit baris berikut di bagian atas `libra_twin_esp32.ino`:
```cpp
const char* WIFI_SSID = "NAMA_WIFI_ATAU_HOTSPOT";
const char* WIFI_PASS = "PASSWORD_WIFI";
const char* MQTT_HOST = "192.168.x.x"; // IP lokal Raspberry Pi di jaringan/hotspot yg sama
```

> **Catatan WiFi Kos:** Karena WiFi `CyberKos` mengaktifkan *AP Isolation*, sambungkan **Raspberry Pi + ESP32** ke **Hotspot HP** yang sama (atau router sendiri) saat menjalankan demo/uji coba, lalu masukkan IP Raspberry Pi di hotspot tersebut ke `MQTT_HOST`.

## 4. Uji Cepat via Serial Monitor (115200 baud)
Setelah upload, buka **Serial Monitor (115200 baud)** dan ketik:
- `status` — cek status WiFi, MQTT, dan `VersionReg` kedua RC522 (`0x92` = terdeteksi).
- `test_led` — jalankan uji LED D1–D6 (A1–C2).
- `test_buzzer` — uji bunyi buzzer.
- `rescan` — inisialisasi ulang kedua RC522.
- `clear` — matikan LED & buzzer.

## 5. Cara Menambah Rak Baru (Multi-ESP32)
Untuk menambah rak baru (misal Rak D & E pada ESP32 kedua), cukup ubah di `libra_twin_esp32.ino`:
- `NODE_ID` → misal `"esp32-rak-de"`
- `COMPARTMENTS[]` → misal `{"D1", "D2", "E1", "E2", ...}`
- `READER_NAMES[]` → misal `{"RAK D", "RAK E"}`

Server Raspberry Pi otomatis mengenali node baru tanpa perlu ubah kode backend!
