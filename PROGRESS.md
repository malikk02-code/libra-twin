# Progress LIBRA-TWIN v3.5 — Edge-Server IoT + Multi-User Queue + Embedded AI

**Terakhir diperbarui:** 2026-12-19 (22:34 WIB)  
**Repositori GitHub:** `https://github.com/malikk02-code/libra-twin` (branch `main`, commit terbaru `aadeffe`)  
**URL Publik (Tailscale Funnel):** `https://raspberrypi.tail70b346.ts.net`  
**SSH Raspberry Pi 5 (Tailscale):** `kaii@100.108.199.111` (SSH key aktif tanpa password)

---

## 1. Status Sistem Terkini

### A. Raspberry Pi 5 (CLI Server + Mosquitto MQTT + Tailscale Funnel)
- **Mode:** Headless CLI (`multi-user.target`), RAM `~348 MiB / 7,9 GiB`, load `~0,05`, WiFi power-saving nonaktif.
- **Layanan aktif:** `mosquitto` (`:1883`), `libra-twin.service` (`:8000`, `LIBRA_HW_MODE=mqtt`), `tailscale funnel --bg 8000`.
- **Jaringan terakhir:** Hotspot `holid` (IP lokal `10.129.58.154`), sebelumnya WiFi kampus `TelU-Guest` (IP lokal `10.219.0.8`).
- **Database Pi 5 (`libra_twin.db`):** Berisi 2 buku terdaftar manual dengan stiker RFID fisik:
  1. `id=20` — *5 Menit Mengerti Risky Muhadli* (`Riski Muhadli`, `UID: 53E58B0F140001`, `RAK-A2`)
  2. `id=21` — *buku apa* (`kholid`, `UID: 53357F0F140001`, `RAK-A2`)
- **Sudah ter-deploy di Pi 5:** Multi-User Independen, Antrean FIFO per Rak + Auto-Promote, Relokasi Dinamis RFID (`A1 ↔ A2`), UDP Auto-Discovery (`:18830`), dan Info WiFi/IP Pi 5 di panel `⚙ Petugas → IoT & Demo`.
- **Menunggu deploy saat Pi 5 dinyalakan kembali:** Modul AI/ML terbaru (`ai_engine.py`, update `main.py`, update `static/index.html`, serta `pip install pillow` di venv Pi jika belum terpasang).

### B. ESP8266 NodeMCU v3 (Edge Controller)
- **Pinout fisik aktual:**
  - Shared SPI: `SCK=D5 (GPIO14)`, `MISO=D6 (GPIO12)`, `MOSI=D7 (GPIO13)`, `3V`, `GND`
  - RFID #1 (`RAK-A1`): `SDA=D8 (GPIO15)`, `RST=D3 (GPIO0)` (`VersionReg = 0x92` ✓)
  - RFID #2 (`RAK-A2`): `SDA=D4 (GPIO2)`, `RST=3V` soft-reset `UINT8_MAX` (`VersionReg = 0x92` ✓)
  - LED WS2812B (10 piksel): `DIN=D2 (GPIO4)`, `+5V=VV`, `GND=GND` (`A1`: LED 1–5, `A2`: LED 6–10, brightness `135/255`)
  - Buzzer: `(+)=D1 (GPIO5)`, `(-)=GND` *(sementara lepas, dipasang kembali nanti)*
- **Firmware lokal siap upload (`v3.2.2-esp8266`):** `/home/arch/Documents/Kuliah/Mikroprosesor/libra_twin_esp8266/libra_twin_esp8266.ino` (lolos compile 0 error: RAM 39%, Flash 37%)
  - State machine **Dual-Zone LED Independen** (`A1` & `A2` bisa menyala bersamaan, 6 warna solid + **RGB Pelangi Bergerak 40 FPS**).
  - **Smart Auto-Switch 2 WiFi** (`holid` ↔ `TelU-Guest`).
  - **Auto-Discovery IP Pi 5 Tiga Lapis:** UDP lokal (`:18830`) → Funnel HTTPS (`/api/hardware`) → Fallback IP profil.
  - Versi bersih (tanpa password WiFi) sudah ada di repo `esp8266/libra_twin_esp8266/libra_twin_esp8266.ino`.

### C. Fitur AI/ML Baru (`v3.5`, Commit `aadeffe` — Sudah di GitHub!)
- **`ai_engine.py`:**
  - Indonesian Semantic NLP (`TF-IDF + Cosine Similarity` + Stemmer + Lexicon Sinonim/Mood) + Intent & Lamp Color Parser (`POST /api/ai/chat`).
  - Content-Based Similar Books Recommendation (`GET /api/ai/recommend/{book_id}`).
  - Vision AI: K-Means Dominant Color Clustering + Cover 3D Saver (`static/covers/`) + ML Category Classifier + OCR Field Parser (`POST /api/ai/vision-catalog` & `POST /api/ai/vision-find`).
  - Optional hook lokal LLM Ollama (`LIBRA_OLLAMA_URL`, default fallback RAG <15 ms).
- **Web UI (`static/index.html`):**
  - Floating **`✨ Tanya Libra AI`** (Chat + `🎤` Voice-to-Light Bahasa Indonesia + `🔊` TTS Balasan Suara + `📷` Snap-to-Find + Kartu Buku klik langsung nyalakan lampu!).
  - **`📷 Scan Sampul AI`** di panel `⚙ Petugas → Kelola Buku`.
  - **`✨ Rekomendasi AI — Buku Serupa`** di Modal Buku 3D.

### D. Dokumen Akademik & Video (Folder `/home/arch/Documents/Kuliah/Mikroprosesor`)
- **Laporan Tugas Akhir (36 halaman, sesuai Template Tel-U Surabaya):** `LAPORAN_TUGAS_AKHIR_LIBRA_TWIN.docx`
- **Naskah Pembicara Video (±5–6 menit, 3 pembicara):** `NASKAH_VIDEO_LIBRA_TWIN.md`

---

## 2. Langkah Cepat Saat Lanjut Sesi Berikutnya
1. **Nyalakan Raspberry Pi 5** (otomatis online di Tailscale `kaii@100.108.199.111` & `https://raspberrypi.tail70b346.ts.net` begitu dapat WiFi).
2. **Deploy fitur AI ke Raspberry Pi 5:**
   - Salin `ai_engine.py`, `main.py`, `static/index.html` ke `/home/kaii/libra-twin/` (atau `git pull`), pastikan `pillow` terpasang di venv Pi, lalu reload `pkill -TERM -x uvicorn`.
3. **Upload firmware `v3.2.2-esp8266` ke ESP8266** saat tercolok di `/dev/ttyUSB0`:
   ```bash
   sudo chmod a+rw /dev/ttyUSB0 && arduino-cli upload -p /dev/ttyUSB0 --fqbn esp8266:esp8266:nodemcuv2 /home/arch/Documents/Kuliah/Mikroprosesor/libra_twin_esp8266
   ```
4. **Opsional:** Update `LAPORAN_TUGAS_AKHIR_LIBRA_TWIN.docx` & `NASKAH_VIDEO_LIBRA_TWIN.md` untuk memasukkan bagian fitur baru **Libra AI (Voice-to-Light + Vision Scan Sampul + Rekomendasi AI)** serta sisipkan foto prototipe fisik!
