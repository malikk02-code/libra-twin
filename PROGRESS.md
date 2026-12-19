# Progress LIBRA-TWIN v3 — Raspberry Pi 5 (Server + MQTT) + ESP32 (Edge Controller)

**Terakhir diperbarui:** 2026-12-19 (13:23 WIB)  
**URL Publik (Tailscale Funnel):** `https://raspberrypi.tail70b346.ts.net`  
**SSH Raspberry Pi (Tailscale):** `kaii@100.108.199.111` (SSH key aktif tanpa password)

---

## 1. Status Arsitektur Saat Ini
- **Raspberry Pi 5 (Server — Mode CLI `multi-user.target`):**
  - Load super ringan (`~0.05`, RAM `~348 MiB / 7.9 GiB`), WiFi power-saving sudah dimatikan (`99-disable-wifi-powersave.conf`).
  - `mosquitto` (MQTT Broker, port `1883`, `allow_anonymous true`): **`active`**.
  - `libra-twin.service` (FastAPI + WebSocket + SQLite + `paho-mqtt`, `LIBRA_HW_MODE=mqtt`): **`active`**.
  - `libra-bridge.service` (lama Arduino Uno): **`inactive` (dinonaktifkan)**.
  - `tailscale funnel --bg 8000`: **`active`** di `https://raspberrypi.tail70b346.ts.net`.
  - Uji MQTT end-to-end (`libra/cmd` ↔ `libra/rfid`) sudah lolos (`search` → `verified` → `returned`).
- **Web UI/UX (Opsi C Editorial + Denah 2A + Modal Buku 3D):**
  - 100% CSS native (ringan, siap offline tanpa CDN, mendukung Light & Dark Mode).
  - **Tab `Daftar Buku`:** Tabel fokus dengan sampul 3:4 di kiri (otomatis editorial + dukungan URL sampul), detail & sinopsis lengkap di tengah, serta kode rak (`RAK-A1..C2`), status, dan tombol `Fokus Rak & Lampu` di kanan.
  - **Modal Buku 3D:** Bisa diputar 360° (solid 6 sisi, anti-tembus) + tombol `Buka Halaman 1` dengan animasi flip sampul.
  - **Tab `Denah Rak` (Opsi 2A):** Denah 2D tampak atas (rute dari Pintu Masuk) + Fokus Rak 3D Three.js (lazy-init & bebas bocor memori); klik buku di Rak 3D langsung membuka Modal Buku 3D.
  - **Drawer `⚙ Petugas` (tersembunyi di pojok kanan atas):**
    - Tab **Kelola Buku:** CRUD buku lengkap (`POST/PUT/DELETE /api/books`) + **Auto-tangkap UID RFID** saat stiker baru di-tap.
    - Tab **IoT & Demo:** Status WebSocket & Mosquitto, daftar node ESP32 online, mirror 6 LED (`D1–D6`), Uji LED/Buzzer/Padamkan, Simulasi RFID, Latensi (ms), & Log Sistem.
- **Firmware ESP32 (`esp32/libra_twin_esp32/libra_twin_esp32.ino`):**
  - Pinout sesuai Proposal Bab III Tabel 3.1 (Shared SPI Dual RC522 + 6 LED WS2812B Diode-Drop di `GPIO27`) + Buzzer di `GPIO25` (mendukung Active & Passive).
  - `arduino-cli` + core `esp32:esp32@4.0.0` + 4 library (`PubSubClient`, `ArduinoJson`, `MFRC522`, `Adafruit NeoPixel`) sudah terpasang di laptop Arch Linux dan **lolos compile 0 error**.

---

## 2. Daftar Lanjutan (Next Steps)
- [ ] **Push ke GitHub (`malikk02-code/libra-twin`):** jalankan `gh auth login` di laptop lalu `git -C /home/arch/Documents/Kuliah/Mikroprosesor/libra-twin push origin main`.
- [ ] **Pasang PIN Petugas** (frontend + backend) agar menu `⚙ Petugas` dan endpoint ubah buku/uji hardware aman saat diakses lewat URL publik Funnel.
- [ ] **Upload Firmware ESP32:** setelah mendapat kabel USB data, isi `WIFI_SSID`, `WIFI_PASS`, dan `MQTT_HOST` (gunakan Hotspot HP / jaringan tanpa AP Isolation) lalu flash ke ESP32 DevKitC V4 via `arduino-cli`.
- [ ] **Pasangkan 18 Stiker RFID Lainnya:** gunakan fitur `⚙ Petugas` → `Kelola Buku` → `Edit` → tap stiker di RC522 → klik `Pakai UID` → `Simpan Perubahan`.
- [ ] **Pengujian Metrik Bab V Proposal:** waktu pencarian, ketepatan Dual RFID, latensi klik → LED menyala, usability, dan verifikasi tegangan Diode-Drop (`VDD D1 ≈ 4,2–4,5 V`).
