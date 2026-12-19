#!/usr/bin/env python3
"""
LIBRA-TWIN v2 — Script Uji Hardware Mandiri (Raspberry Pi 5)
=============================================================
Gunakan script ini untuk mengecek wiring sebelum menjalankan server FastAPI.

Contoh pemakaian:
  ./venv/bin/python test_hardware.py            # Menu interaktif
  ./venv/bin/python test_hardware.py --check    # Cek environment, SPI0/SPI1, & deteksi chip RC522
  ./venv/bin/python test_hardware.py --led      # Uji LED D1..D6 (A1..C2) & Diode-Drop
  ./venv/bin/python test_hardware.py --buzzer   # Uji Active Buzzer (GPIO27 / Pin 13)
  ./venv/bin/python test_hardware.py --rfid     # Uji baca live Dual RFID RC522 (Rak A & Rak B)
  ./venv/bin/python test_hardware.py --all      # Uji gabungan: tap RFID -> LED + Buzzer
"""

from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import time
from typing import Dict

from hardware import (
    BuzzerController,
    COLOR_BORROW,
    COLOR_ERR,
    COLOR_OK,
    COLOR_SEARCH,
    COMPARTMENT_LED_INDEX,
    DEFAULT_BUZZER_GPIO,
    DEFAULT_RFID_READERS,
    DualRfidManager,
    LedController,
)

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libra_twin.db")


def load_books_by_uid() -> Dict[str, dict]:
    if not os.path.exists(DB_PATH):
        return {}
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT id, comp, title, uid, borrowed FROM books").fetchall()
    conn.close()
    return {r["uid"].strip().upper(): dict(r) for r in rows if r["uid"]}


def run_check() -> None:
    print("=" * 62)
    print("LIBRA-TWIN v2 · DIAGNOSTIK HARDWARE RASPBERRY PI 5")
    print("=" * 62)

    print("\n[1] Cek Modul Python di venv:")
    for mod in ("spidev", "pi5neo", "lgpio", "gpiozero", "gpiod"):
        try:
            __import__(mod)
            print(f"  OK     : {mod}")
        except ImportError:
            tag = "WAJIB" if mod in ("spidev", "pi5neo") else ("DISARANKAN" if mod == "lgpio" else "opsional")
            print(f"  BELUM  : {mod} ({tag})")

    print("\n[2] Cek Device SPI & GPIO Linux:")
    led_spi = os.getenv("LIBRA_LED_SPI", "/dev/spidev1.0")
    for path, desc in [
        ("/dev/spidev0.0", "SPI0 CE0 -> RC522 #1 (RAK A)"),
        ("/dev/spidev0.1", "SPI0 CE1 -> RC522 #2 (RAK B)"),
        (led_spi, "SPI1 MOSI (GPIO20/Pin 38) -> LED WS2812B"),
        ("/dev/gpiochip4", "GPIO RP1 Pi 5 (RST GPIO22 & GPIO17)"),
        ("/dev/gpiochip0", "GPIO Chip 0"),
    ]:
        ok = os.path.exists(path)
        print(f"  {'ADA' if ok else 'TIDAK':<6} : {path:<18} ({desc})")

    if not os.path.exists(led_spi):
        print("\n  [!] Tips aktifkan SPI1 untuk LED WS2812B:")
        print("      Tambahkan baris berikut ke /boot/firmware/config.txt lalu reboot:")
        print("      dtoverlay=spi1-1cs")

    print("\n[3] Cek Koneksi Chip RC522 (VersionReg):")
    rfid = DualRfidManager(mode="auto")
    st = rfid.get_state()
    if st["mode"] == "mock":
        print(f"  [!] RFID dalam mode MOCK: {st['error']}")
    else:
        for name, info in st["readers"].items():
            if info.get("ok"):
                print(
                    f"  OK     : {name} ({info['device']}, RST=GPIO{info['rst_gpio']} [{info.get('rst_backend')}]) "
                    f"-> VersionReg={info['version']}"
                )
            else:
                print(f"  GAGAL  : {name} -> {info}")
    rfid.close()

    print("\n[4] Cek Active Buzzer (GPIO27 / Pin 13):")
    buzzer_gpio = int(os.getenv("LIBRA_BUZZER_GPIO", str(DEFAULT_BUZZER_GPIO)))
    buzzer = BuzzerController(gpio_pin=buzzer_gpio, mode="auto")
    bst = buzzer.get_state()
    if bst["mode"] == "rpi":
        print(f"  OK     : Active Buzzer di GPIO{bst['gpio']} (Pin 13, backend={bst['backend']})")
    else:
        print(f"  [!] Buzzer dalam mode {bst['mode'].upper()}: {bst['error']}")
    buzzer.close()
    print()


def run_buzzer_test() -> None:
    buzzer_gpio = int(os.getenv("LIBRA_BUZZER_GPIO", str(DEFAULT_BUZZER_GPIO)))
    print("=" * 62)
    print(f"UJI ACTIVE BUZZER · GPIO{buzzer_gpio} (Pin 13)")
    print("=" * 62)

    buzzer = BuzzerController(gpio_pin=buzzer_gpio, mode="auto")
    if buzzer.mode != "rpi":
        print(f"[!] Buzzer berjalan dalam mode {buzzer.mode.upper()} ({buzzer.init_error})")

    try:
        print("1) Beep mulai cari (1x singkat)...")
        buzzer.beep_locate()
        time.sleep(0.5)

        print("2) Beep terverifikasi (2x sukses)...")
        buzzer.beep_verified()
        time.sleep(0.8)

        print("3) Beep salah buku (3x peringatan)...")
        buzzer.beep_wrong_book()
        time.sleep(1.2)

        print("[SELESAI] Uji buzzer selesai.")
    except KeyboardInterrupt:
        print("\nDihentikan oleh pengguna.")
    finally:
        buzzer.close()


def run_led_test() -> None:
    led_spi = os.getenv("LIBRA_LED_SPI", "/dev/spidev1.0")
    brightness = float(os.getenv("LIBRA_LED_BRIGHTNESS", "0.65"))
    print("=" * 62)
    print(f"UJI LED WS2812B (D1..D6) · Device={led_spi} · Brightness={brightness:.0%}")
    print("=" * 62)

    led = LedController(spi_device=led_spi, num_leds=6, brightness=brightness, mode="auto")
    if led.mode != "rpi":
        print(f"[!] LED berjalan dalam mode MOCK ({led.init_error})")
        print("    (Simulasi urutan tetap dijalankan di terminal agar mudah dicek.)")

    try:
        print("\n1) Uji berjalan tiap kompartemen (A1..C2) warna KUNING:")
        for comp, idx in COMPARTMENT_LED_INDEX.items():
            print(f"   -> Menyalakan D{idx + 1} (Kompartemen {comp})")
            led.show_searching(comp)
            time.sleep(0.8)
        led.clear()
        time.sleep(0.4)

        print("\n2) Uji semua warna status di D1..D6:")
        for label, color in [
            ("KUNING (Cari)", COLOR_SEARCH),
            ("HIJAU (Terverifikasi / Kembali)", COLOR_OK),
            ("BIRU (Pinjam Langsung)", COLOR_BORROW),
            ("MERAH (Salah Buku)", COLOR_ERR),
        ]:
            print(f"   -> Semua LED: {label}")
            led.fill(color)
            time.sleep(1.0)
        led.clear()

        print("\n3) Uji verifikasi Diode-Drop (semua LED menyala kuning selama 4 detik):")
        print("   Silakan ukur tegangan VDD D1 (target ~4.2V - 4.5V) dan rail 5V bila perlu...")
        led.fill(COLOR_SEARCH)
        time.sleep(4.0)
        led.clear()
        print("\n[SELESAI] Semua LED dimatikan.")
    except KeyboardInterrupt:
        print("\nDihentikan oleh pengguna.")
    finally:
        led.close()


def run_rfid_test(with_led: bool = False) -> None:
    print("=" * 62)
    print("UJI DUAL RFID RC522 (MODE TAP) · Tekan Ctrl+C untuk berhenti")
    print("=" * 62)

    books = load_books_by_uid()
    print(f"Database dimuat: {len(books)} buku dari {DB_PATH}")
    print("Pinout default:")
    for cfg in DEFAULT_RFID_READERS:
        print(f"  - {cfg['name']}: /dev/spidev{cfg['bus']}.{cfg['device']} | RST=GPIO{cfg['rst_gpio']}")

    led = None
    buzzer = None
    if with_led:
        led_spi = os.getenv("LIBRA_LED_SPI", "/dev/spidev1.0")
        led = LedController(spi_device=led_spi, num_leds=6, mode="auto")
        buzzer_gpio = int(os.getenv("LIBRA_BUZZER_GPIO", str(DEFAULT_BUZZER_GPIO)))
        buzzer = BuzzerController(gpio_pin=buzzer_gpio, mode="auto")
        print(f"Mode LED: {led.mode.upper()} ({led_spi}) | Mode Buzzer: {buzzer.mode.upper()} (GPIO{buzzer_gpio})")

    def on_tap(uid: str, reader_name: str) -> None:
        book = books.get(uid)
        ts = time.strftime("%H:%M:%S")
        if book:
            print(f"[{ts}] [{reader_name}] UID={uid} -> TERDAFTAR: \"{book['title']}\" (Kompartemen {book['comp']})")
            if led:
                led.show_verified(book["comp"], hold_sec=1.5)
            if buzzer:
                buzzer.beep_verified()
        else:
            print(f"[{ts}] [{reader_name}] UID={uid} -> BELUM TERDAFTAR di libra_twin.db")
            if led:
                led.show_unknown_tag(reader_name)
            if buzzer:
                buzzer.beep_unknown()

    rfid = DualRfidManager(on_tap=on_tap, mode="auto")
    st = rfid.get_state()
    if st["mode"] != "rpi":
        print(f"\n[!] RFID tidak aktif ({st['error'] or st['readers']}).")
        rfid.close()
        if led:
            led.close()
        if buzzer:
            buzzer.close()
        return

    print("\nStatus Reader:")
    for name, info in st["readers"].items():
        print(f"  - {name}: ok={info.get('ok')} version={info.get('version', '-')} ({info.get('note', info.get('error', ''))})")

    print("\nTempelkan (tap) stiker RFID buku ke Reader Rak A atau Rak B...")
    rfid.start()
    try:
        while True:
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nPengujian RFID dihentikan.")
    finally:
        rfid.close()
        if led:
            led.close()
        if buzzer:
            buzzer.close()


def interactive_menu() -> None:
    while True:
        print("\n=== LIBRA-TWIN v2 · MENU UJI HARDWARE ===")
        print("1. Diagnostik environment, SPI0/SPI1, chip RC522, & Buzzer")
        print("2. Uji LED WS2812B (D1..D6 + cek Diode-Drop)")
        print("3. Uji Active Buzzer (GPIO27 / Pin 13)")
        print("4. Uji baca live Dual RFID RC522 (Rak A & Rak B)")
        print("5. Uji gabungan (Tap RFID -> LED + Buzzer)")
        print("0. Keluar")
        choice = input("Pilih [0-5]: ").strip()
        if choice == "1":
            run_check()
        elif choice == "2":
            run_led_test()
        elif choice == "3":
            run_buzzer_test()
        elif choice == "4":
            run_rfid_test(with_led=False)
        elif choice == "5":
            run_rfid_test(with_led=True)
        elif choice == "0":
            break
        else:
            print("Pilihan tidak dikenali.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Script uji hardware LIBRA-TWIN v2 (Raspberry Pi 5)")
    parser.add_argument("--check", action="store_true", help="Cek SPI0/SPI1, library, deteksi chip RC522, & Buzzer")
    parser.add_argument("--led", action="store_true", help="Uji strip 6 LED WS2812B (D1..D6)")
    parser.add_argument("--buzzer", action="store_true", help="Uji Active Buzzer (GPIO27 / Pin 13)")
    parser.add_argument("--rfid", action="store_true", help="Uji baca live Dual RC522 (Rak A & Rak B)")
    parser.add_argument("--all", action="store_true", help="Uji gabungan RFID + LED + Buzzer")
    args = parser.parse_args()

    if args.check:
        run_check()
    elif args.led:
        run_led_test()
    elif args.buzzer:
        run_buzzer_test()
    elif args.rfid:
        run_rfid_test(with_led=False)
    elif args.all:
        run_rfid_test(with_led=True)
    else:
        if sys.stdin.isatty():
            interactive_menu()
        else:
            run_check()


if __name__ == "__main__":
    main()
