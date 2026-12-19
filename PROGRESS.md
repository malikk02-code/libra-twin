# Progress LIBRA-TWIN v2 — Direct Wiring Raspberry Pi 5

**Terakhir diperbarui:** 2026-12-08 (16:11 WIB)  
**Status:** `dtoverlay=spi1-1cs` sudah aktif (`/dev/spidev1.0` muncul), dan `libra-twin.service` sudah otomatis berjalan di mode `rpi` untuk **LED WS2812B** (`Pi5Neo` / SPI1), **Dual RC522** (`VersionReg=0x92` Rak A & Rak B / SPI0), serta **Buzzer** (`GPIO27` / `gpiod-v2`). Dari hasil pengecekan fisik terbaru: **RFID sudah membaca tag (`E6348005` & `C7BD7F05`) tapi agak delay**, sedangkan **LED & Buzzer belum menyala secara fisik** meski sinyal software sudah terbukti keluar di pin Pi 5. Rincian temuan & checklist lanjutannya tercatat di Bagian 5 di bawah.

---

## 1. Keputusan Arsitektur (Final)
- **Controller:** Raspberry Pi 5 langsung (menggantikan Arduino Uno + `uno_bridge.py`).
- **Catu Daya:** Single Supply dari adaptor **USB-C 5V 5A** Pi 5:
  - Pin `3.3V` → 2× modul RFID RC522.
  - Pin `5V` → 6× LED WS2812B (`D1`–`D6`) dengan **Metode Diode-Drop (`1N4007` + `C5 100µF` + `R 330Ω`)**, brightness dibatasi **65%** di software.
- **Pemisahan Bus SPI (Anti-Konflik) & Buzzer:**
  - **SPI0** (`/dev/spidev0.0` & `/dev/spidev0.1`) → **Dual RFID RC522** (Rak A & Rak B).
  - **SPI1** (`/dev/spidev1.0`, **GPIO20 / Pin 38**) → **LED WS2812B** lewat `Pi5Neo`.
  - **Active Buzzer** (**GPIO27 / Pin 13**) → umpan balik audio (cari buku, terverifikasi, pinjam/kembali, salah buku, tag tak dikenal).
  - *(Catatan penting: **JANGAN** pakai `GPIO18 / PWM0` seperti di `skematik.jpeg` karena `rpi_ws281x` tidak kompatibel dengan chip RP1 di Raspberry Pi 5.)*
- **Mode RFID:** **Mode Tap** (anti-double-tap: kartu harus dijauhkan >0,6 detik + cooldown 2 detik):
  - **Saat mencari buku:**
    - Tap buku benar → `borrowed = 1`, LED kompartemen **Hijau** (~1,8 dtk) → padam, UI terverifikasi.
    - Tap buku salah → status buku salah **TIDAK diubah**, LED target **kedip Merah 3×** → kembali **Kuning**, UI tampilkan peringatan.
  - **Saat idle (toggle):**
    - Tap buku tersedia (`borrowed = 0`) → **Pinjam langsung** (`borrowed = 1`), LED **Biru/Cyan** (~1,5 dtk) → padam.
    - Tap buku dipinjam (`borrowed = 1`) → **Kembalikan** (`borrowed = 0`), LED **Hijau** (~1,5 dtk) → padam.
  - **Tag tak dikenal:** Tampilkan UID di log UI + LED rak terkait kedip **Merah 2×**.
- **Mapping LED (`D1`–`D6`):**
  - `D1` (index 0) = `A1` | `D2` (index 1) = `A2`
  - `D3` (index 2) = `B1` | `D4` (index 3) = `B2`
  - `D5` (index 4) = `C1` | `D6` (index 5) = `C2`

---

## 2. Panduan Wiring Fisik (Referensi Saat Colok Sensor)

> **Peringatan sebelum merakit:** Pastikan Raspberry Pi 5 dalam keadaan **mati (power off)** saat mencolok/melepas kabel jumper, dan cek ulang polaritas **Dioda 1N4007** serta **Kapasitor C5 100µF** sebelum menyalakan daya.

### A. Dual RFID RC522 (SPI0)
| Pin RC522 | RC522 #1 (RAK A) | RC522 #2 (RAK B) | Pin Fisik Pi 5 | GPIO Pi 5 |
| :--- | :--- | :--- | :--- | :--- |
| `3.3V` | Gabung | Gabung | **Pin 1** | `3.3V` |
| `GND` | Gabung | Gabung | **Pin 6** | `GND` |
| `SCK` | Gabung | Gabung | **Pin 23** | `GPIO11` (`SPI0 SCLK`) |
| `MOSI` | Gabung | Gabung | **Pin 19** | `GPIO10` (`SPI0 MOSI`) |
| `MISO` | Gabung | Gabung | **Pin 21** | `GPIO9` (`SPI0 MISO`) |
| `SDA (SS)` | **Pin 24** (`GPIO8 / CE0`) | **Pin 26** (`GPIO7 / CE1`) | Pin 24 / 26 | `SPI0 CE0` / `CE1` |
| `RST` | **Pin 15** (`GPIO22`) | **Pin 11** (`GPIO17`) | Pin 15 / 11 | `GPIO22` / `GPIO17` |
| `IRQ` | Tidak dipakai | Tidak dipakai | — | — |

### B. LED Strip WS2812B (D1–D6) + Metode Diode-Drop (SPI1)
| Bagian | Koneksi yang Benar |
| :--- | :--- |
| **Jalur Data LED** | **Pin 38 (`GPIO20 / SPI1 MOSI`)** → **Resistor 330 Ω** → **`DIN` D1** |
| **Rantai Data** | `DOUT D1` → `DIN D2` → `DOUT D2` → `DIN D3` → `DOUT D3` → `DIN D4` → `DOUT D4` → `DIN D5` → `DOUT D5` → `DIN D6` |
| **VDD D1 (Diode-Drop)** | **Pin 2 (`5V`)** → **Anoda 1N4007** *(sisi tanpa gelang)* → **Katoda 1N4007** *(sisi ada gelang perak)* → **`VDD` D1** (≈ 4,3V) |
| **Kapasitor C5 (100 µF)** | Kaki **`(+)`** ke **`VDD` D1** *(setelah katoda dioda)*, kaki **`(-)`** *(sisi garis putih/pendek)* ke **`GND`** |
| **VDD D2–D6** | **Pin 2 / Pin 4 (`5V`)** langsung ke `VDD` D2, D3, D4, D5, D6 |
| **Common GND** | **Pin 6 / 9 / 14 / 39 (`GND`)** terhubung bersama ke GND RC522 #1, RC522 #2, D1–D6, dan kaki `(-)` C5 |

### C. Active Buzzer (GPIO27)
| Pin Buzzer | Pin Fisik Pi 5 | GPIO Pi 5 |
| :--- | :--- | :--- |
| `Positif (+)` | **Pin 13** | `GPIO27` |
| `Negatif (-)` | **GND** | `GND` |

---

## 3. File yang Sudah Selesai Dibuat / Diperbarui
- [x] `hardware.py` — Driver Pi 5 native (`MFRC522Pi5` via `spidev` + `gpiod`/`lgpio`, `LedController` via `Pi5Neo` SPI1, `BuzzerController` Active Buzzer GPIO27, `DualRfidManager` Mode Tap, `HardwareManager` dengan auto-fallback mock).
- [x] `test_hardware.py` — Script pengujian mandiri (`--check`, `--led`, `--buzzer`, `--rfid`, `--all`, atau mode interaktif).
- [x] `main.py` — Integrasi langsung `HardwareManager` (FastAPI `lifespan`), logika penuh **Mode Tap**, sinkronisasi LED + Buzzer di semua endpoint, serta endpoint monitoring `GET /api/hardware`.
- [x] `static/index.html` — Penyesuaian teks panduan UI ke Mode Tap.
- [x] `requirements.txt` — Daftar dependensi Python lengkap (`spidev` + `gpiod` terpasang di `./venv`).
- [x] Uji diagnostik hardware riil (`--check` & `--buzzer`): **Dual RC522 terdeteksi `VersionReg=0x92` (Rak A & Rak B) & Active Buzzer GPIO27 aktif (`gpiod-v2`)**.
- [x] `dtoverlay=spi1-1cs` di `/boot/firmware/config.txt` sudah aktif (`/dev/spidev1.0` + `GPIO20 = SPI1_MOSI` terkonfirmasi).
- [x] `libra-twin.service` (systemd) sudah terpasang dan aktif otomatis saat boot.
- [ ] `libra-bridge.service` (systemd lama untuk Arduino Uno) **masih enabled & crash-loop** tiap 2 detik (`ModuleNotFoundError: No module named 'serial'`) → perlu dinonaktifkan (`sudo systemctl disable --now libra-bridge.service`).
- [ ] `uno_bridge.py` — Dibiarkan sebagai arsip versi Arduino Uno (tidak perlu dijalankan lagi).

---

## 4. Checklist Setelah Raspberry Pi 5 Dinyalakan Kembali

### Langkah 1 — Aktifkan SPI1 di Raspberry Pi 5
Tambahkan baris berikut ke `/boot/firmware/config.txt`:
```ini
dtoverlay=spi1-1cs
```
Lalu reboot:
```bash
sudo reboot
```
Pastikan setelah reboot muncul `/dev/spidev1.0` bersama `/dev/spidev0.0` dan `/dev/spidev0.1`:
```bash
ls -l /dev/spidev*
```

### Langkah 2 — Install Dependensi Hardware ke `venv`
```bash
cd /home/kaii/libra-twin
./venv/bin/pip install spidev lgpio
```
*(Jika `lgpio` gagal build dari source, install header sistem dulu: `sudo apt update && sudo apt install -y swig liblgpio-dev`, lalu ulangi perintah `pip install` di atas.)*

### Langkah 3 — Uji Wiring Bertahap dengan `test_hardware.py`
```bash
# 1) Cek modul, SPI0/SPI1, dan pastikan VersionReg kedua RC522 bukan 0x00 / 0xFF
./venv/bin/python test_hardware.py --check

# 2) Uji LED D1..D6 (A1..C2) & ukur tegangan VDD D1 dengan multimeter (target ~4.2V-4.5V)
./venv/bin/python test_hardware.py --led

# 3) Uji baca live Dual RC522 (Rak A & Rak B) dengan stiker RFID
./venv/bin/python test_hardware.py --rfid

# 4) Uji gabungan: tap tag buku -> LED kompartemen langsung menyala
./venv/bin/python test_hardware.py --all
```

### Langkah 4 — Jalankan Server LIBRA-TWIN v2
```bash
cd /home/kaii/libra-twin
./venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```
- Buka Web UI: `http://<IP-RASPI>:8000`
- Cek status hardware live: `http://<IP-RASPI>:8000/api/hardware`
- *(Opsional untuk testing tanpa sensor: `LIBRA_HW_MODE=mock ./venv/bin/uvicorn main:app --port 8000`)*

---

## 5. Hasil Pengecekan Terbaru (2026-12-08 16:10 WIB)

Semua subsistem di `libra-twin.service` terverifikasi berjalan normal dari sisi software & kernel Pi 5 (`GET /api/hardware` semuanya `mode: "rpi"`, `error: null`):

1. **RFID Jalan tapi Agak Delay — Penyebab Utama Ditemukan (Konflik Proses):**
   - `libra-twin.service` (PID 935) otomatis berjalan saat boot dan terus polling `/dev/spidev0.0` & `/dev/spidev0.1`.
   - Di saat bersamaan, `test_hardware.py --rfid` juga sempat dijalankan di terminal sehingga **2 proses berebut SPI0** dan menimpa register/FIFO RC522 → pembacaan jadi delay/intermiten.
   - Service lama `libra-bridge.service` masih `enabled` dan crash-loop tiap 2 detik.
   - **Catatan penting saat tes:** selalu jalankan `sudo systemctl stop libra-twin.service` sebelum menjalankan `test_hardware.py` (`--check`, `--led`, `--buzzer`, `--rfid`, `--all`) agar tidak bentrok SPI0 dan tidak menyebabkan GPIO27 kena `OSError: Device or resource busy` (yang bikin buzzer jatuh ke mode `MOCK` di `test_hardware.py`).
   - Catatan software: di `hardware.py`, default anti-double-tap adalah `cooldown_sec = 2.0` detik & `release_sec = 0.6` detik.

2. **Buzzer Tidak Berbunyi — GPIO27 Sudah Terbukti Toggle HIGH/LOW:**
   - Diuji langsung dengan `pinctrl get 27` saat memicu event buzzer API: pin fisik **GPIO27 (Pin 13)** benar-benar berubah `hi` / `lo` sesuai pola beep.
   - Kemungkinan penyebab di sisi fisik:
     - Buzzer ternyata tipe **Passive Buzzer** (butuh gelombang kotak ~2–4 kHz / PWM, tidak akan bunyi jika hanya diberi DC HIGH).
     - Salah pin fisik (Pin 13 = baris kiri/ganjil, pin ke-7 dari atas), kabel longgar, polaritas `(+)/(-)` terbalik, atau buzzer 5V yang kurang arus/tegangan di 3.3V GPIO Pi 5.

3. **LED WS2812B Tidak Menyala — SPI1 Sudah Terbukti Mengirim Data:**
   - `/dev/spidev1.0` aktif, `pinctrl get 20` menunjukkan `GPIO20 = SPI1_MOSI` (Pin fisik 38), dan `/sys/bus/spi/devices/spi1.0/statistics/` mencatat **52 transfer (7.488 byte, 0 error, 0 timeout)**.
   - Kemungkinan penyebab di sisi fisik:
     - **Belum pasang Dioda 1N4007 (Diode-Drop):** di file `pin` tercatat `5v = 5v`; jika VDD D1 langsung 5.1V dari Pi 5, ambang `V_IH` WS2812B ≈ 3.57V > 3.3V sinyal GPIO20 sehingga LED tidak terbaca.
     - **Arah Dioda 1N4007 terbalik** (gelang perak/katoda harus menghadap VDD D1, bukan 5V Pi).
     - **Salah ujung strip (`DIN` vs `DOUT`)** — kabel data dari Pin 38 harus ke `DIN` (panah menjauhi kabel).
     - **Posisi Pin fisik 38** (baris kanan/genap, pin ke-2 dari bawah di atas Pin 40) atau **Common GND** belum tersambung.

---

## 6. Rencana Lanjutan (Saat Melanjutkan Nanti)
- [ ] Matikan service lama Arduino: `sudo systemctl disable --now libra-bridge.service`.
- [ ] Pastikan hanya 1 proses yang akses SPI0 (hentikan `test_hardware.py --rfid` saat `libra-twin.service` jalan, atau stop `libra-twin.service` dulu saat ingin jalankan `test_hardware.py`).
- [ ] Uji cepat Buzzer: sentuhkan kaki `(+)` ke Pin 1 (`3.3V`) dan `(-)` ke `GND` (serta cek `5V` jika perlu) untuk memastikan **Active vs Passive Buzzer**.
  - Jika ternyata **Passive Buzzer**, update `BuzzerController` di `hardware.py` agar membangkitkan sinyal nada ~2–3 kHz.
- [ ] Cek fisik LED WS2812B: verifikasi Dioda `1N4007` (arah katoda & tegangan VDD D1 ≈ 4.2–4.5V), arah `DIN`, Pin 38 (`GPIO20`), dan Common GND, lalu uji ulang dengan `./venv/bin/python test_hardware.py --led` (setelah stop `libra-twin.service`).
- [ ] Cek responsivitas RFID tanpa bentrok proses (jika masih dirasa kurang cepat, sesuaikan `LIBRA_RFID_COOLDOWN` / `release_sec` di `hardware.py`).
- [ ] Verifikasi penuh alur End-to-End (Web UI + LED + Buzzer + Dual RFID) dengan 2 UID fisik yang sudah terdaftar di `libra_twin.db`:
  - `E6348005` → *Laskar Pelangi* (`A1`)
  - `C7BD7F05` → *Clean Code* (`B2`)
- [ ] Daftarkan UID stiker RFID untuk 18 buku lainnya ke `libra_twin.db` (bisa baca UID-nya lewat `test_hardware.py --rfid` atau log Web UI).
- [ ] Pengujian metrik Bab V Proposal: waktu pencarian, ketepatan Dual RFID, latensi klik → LED menyala, dan verifikasi tegangan Diode-Drop.
