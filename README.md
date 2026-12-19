# LIBRA-TWIN v3 — Digital Twin Perpustakaan (Raspberry Pi + MQTT + ESP32)

Sistem *Digital Twin* perpustakaan yang menghubungkan katalog web interaktif 2D/3D dengan panduan LED rak fisik dan verifikasi buku berbasis RFID.

## Arsitektur Sistem

```text
Web Browser (UI 2D/3D)
       │  HTTP / WebSocket (:8000)
       ▼
Raspberry Pi 5 (Server: FastAPI + SQLite + Mosquitto MQTT :1883)
       │  WiFi / MQTT (libra/cmd, libra/rfid, libra/status/+)
       ▼
ESP32 DevKitC V4 (Edge Controller: 6× LED WS2812B + Dual RC522 + Buzzer)
```

- **Raspberry Pi 5 (Server):** Menjalankan Web UI 2D/3D (`static/index.html`), backend FastAPI + WebSocket (`main.py`), database SQLite (`libra_twin.db`), serta MQTT Broker (`mosquitto`).
- **ESP32 DevKitC V4 (Edge Controller):** Menerima perintah rak lewat MQTT (`libra/cmd`), menyalakan 6 LED WS2812B (`D1`–`D6` dengan Metode Diode-Drop `1N4007`), membaca Dual RFID RC522 pada shared SPI bus, membunyikan buzzer (`GPIO25`), dan mengirim event tap balik ke server (`libra/rfid`).
- **Skalabilitas Multi-Rak:** Menambah rak baru cukup dengan menambah node ESP32 baru dengan `NODE_ID` dan daftar `COMPARTMENTS[]` berbeda tanpa mengubah kode server.

## Struktur Proyek

| Path | Deskripsi |
| :--- | :--- |
| `main.py` | Server FastAPI + WebSocket + SQLite (mode default `LIBRA_HW_MODE=mqtt`) |
| `mqtt_hardware.py` | Client MQTT (`paho-mqtt`) untuk komunikasi dua arah dengan semua node ESP32 |
| `static/index.html` | Web UI interaktif (denah 2D + tampilan rak 3D Three.js + log real-time) |
| `setup_mqtt_raspi.sh` | Script otomatis install & konfigurasi Mosquitto + `libra-twin.service` di Raspi |
| `esp32/libra_twin_esp32/libra_twin_esp32.ino` | Firmware Arduino ESP32 (MQTT + Dual RC522 + WS2812B + Buzzer) |
| `esp32/libra_twin_esp32/README.md` | Panduan wiring ESP32, library Arduino, dan ekspansi multi-rak |
| `hardware.py`, `test_hardware.py` | Arsip driver versi Direct Wiring Raspberry Pi 5 (`LIBRA_HW_MODE=rpi`) |
| `uno_bridge.py` | Arsip bridge serial versi Arduino Uno lama |

## Protokol MQTT

| Topik | Arah | Contoh Payload |
| :--- | :--- | :--- |
| `libra/cmd` | Raspi → ESP32 | `{"action":"search","comp":"A1","uid":"E6348005","buzzer":"locate"}` |
| `libra/rfid` | ESP32 → Raspi | `{"node":"esp32-rak-ab","reader":"RAK A","uid":"E6348005"}` |
| `libra/status/<node_id>` | ESP32 → Raspi *(retained + LWT)* | `{"node":"esp32-rak-ab","online":true,"ip":"192.168.43.50","comps":["A1",...]}` |

## Setup Cepat

### 1. Server Raspberry Pi
```bash
python3 -m venv venv
./venv/bin/pip install -r requirements.txt
sudo bash setup_mqtt_raspi.sh
```
Web UI tersedia di `http://<IP-RASPI>:8000` dan monitoring node ESP32 di `http://<IP-RASPI>:8000/api/hardware`.

### 2. Firmware ESP32
Lihat panduan lengkap wiring, daftar library (`PubSubClient`, `ArduinoJson`, `MFRC522`, `Adafruit NeoPixel`), dan cara compile/upload di [`esp32/libra_twin_esp32/README.md`](esp32/libra_twin_esp32/README.md).
