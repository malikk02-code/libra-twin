"""
LIBRA-TWIN v2 Hardware Driver for Raspberry Pi 5 (Direct Wiring)
================================================================
Pinout (Anti-Konflik SPI0 vs SPI1):
  - SPI0 (Dual RFID RC522):
      SCLK = GPIO11 (Pin 23)
      MOSI = GPIO10 (Pin 19)
      MISO = GPIO9  (Pin 21)
      CE0  = GPIO8  (Pin 24) -> /dev/spidev0.0 (RC522 #1 - RAK A)
      CE1  = GPIO7  (Pin 26) -> /dev/spidev0.1 (RC522 #2 - RAK B)
      RST1 = GPIO22 (Pin 15) -> RST RC522 #1 (RAK A)
      RST2 = GPIO17 (Pin 11) -> RST RC522 #2 (RAK B)
  - SPI1 (LED WS2812B via Pi5Neo + Diode-Drop 1N4007):
      MOSI = GPIO20 (Pin 38) -> R 330 ohm -> DIN D1 (/dev/spidev1.0)
      Aktifkan di /boot/firmware/config.txt: dtoverlay=spi1-1cs
  - Active Buzzer (GPIO Output):
      Positif = GPIO27 (Pin 13), GND = GND

Environment variables (opsional):
  - LIBRA_HW_MODE        : "auto" (default), "rpi", atau "mock"
  - LIBRA_LED_SPI        : "/dev/spidev1.0" (default)
  - LIBRA_LED_COUNT      : "6" (default)
  - LIBRA_LED_BRIGHTNESS : "0.65" (default, rentang 0.1 - 1.0)
  - LIBRA_RFID_BUS       : "0" (default)
  - LIBRA_RFID_SPEED_HZ  : "1000000" (default 1 MHz untuk stabilitas kabel jumper)
  - LIBRA_RFID_COOLDOWN  : "2.0" (detik, anti-double-tap)
  - LIBRA_BUZZER_GPIO    : "27" (default GPIO27 / Pin 13; isi "-1" untuk nonaktifkan)
"""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("libra_twin.hardware")

# Mapping kompartemen rak -> indeks LED WS2812B (D1..D6 = index 0..5)
COMPARTMENT_LED_INDEX: Dict[str, int] = {
    "A1": 0,  # D1
    "A2": 1,  # D2
    "B1": 2,  # D3
    "B2": 3,  # D4
    "C1": 4,  # D5
    "C2": 5,  # D6
}

SHELF_LED_INDICES: Dict[str, List[int]] = {
    "RAK A": [0, 1],
    "RAK B": [2, 3],
    "RAK C": [4, 5],
}

# Warna dasar RGB (sebelum dikalikan brightness)
COLOR_OFF = (0, 0, 0)
COLOR_SEARCH = (255, 165, 0)    # Kuning/Amber: buku sedang dicari
COLOR_OK = (0, 220, 90)         # Hijau: terverifikasi / dikembalikan
COLOR_BORROW = (0, 175, 255)    # Biru/Cyan: pinjam langsung saat idle
COLOR_ERR = (255, 25, 25)       # Merah: salah buku / tag tak dikenal

# Konfigurasi default Dual RC522 di SPI0
DEFAULT_RFID_READERS = [
    {"name": "RAK A", "bus": 0, "device": 0, "rst_gpio": 22},  # CE0 (Pin 24), RST GPIO22 (Pin 15)
    {"name": "RAK B", "bus": 0, "device": 1, "rst_gpio": 17},  # CE1 (Pin 26), RST GPIO17 (Pin 11)
]

# Konfigurasi default Active Buzzer (Positif = Pin 13 / GPIO27)
DEFAULT_BUZZER_GPIO = 27


# ======================================================================
# GPIO Output Helper (Raspberry Pi 5 RP1 compatible: lgpio / gpiod / gpiozero)
# ======================================================================

class GpioOutputPin:
    """Kontrol pin output GPIO Pi 5 (untuk pin RST RC522 dan Active Buzzer)."""

    def __init__(self, bcm_pin: int, initial_high: bool = True, label: str = "gpio"):
        self.bcm_pin = bcm_pin
        self.label = label
        self.backend = "none"
        self._handle = None
        self._obj = None
        self._init_pin(initial_high)

    def _init_pin(self, initial_high: bool) -> None:
        val = 1 if initial_high else 0

        # 1. Prioritas utama di Pi 5: lgpio
        try:
            import lgpio  # type: ignore

            # Di Pi 5 modern, gpiochip4 adalah symlink ke gpiochip0 (RP1)
            for chip in (4, 0):
                try:
                    h = lgpio.gpiochip_open(chip)
                    lgpio.gpio_claim_output(h, self.bcm_pin, val)
                    self._handle = (lgpio, h)
                    self.backend = f"lgpio(chip{chip})"
                    return
                except Exception:
                    continue
        except ImportError:
            pass

        # 2. Fallback: gpiozero
        try:
            from gpiozero import DigitalOutputDevice  # type: ignore

            self._obj = DigitalOutputDevice(self.bcm_pin, initial_value=initial_high)
            self.backend = "gpiozero"
            return
        except Exception:
            pass

        # 3. Fallback: gpiod v2 / v1
        try:
            import gpiod  # type: ignore

            if hasattr(gpiod, "request_lines"):
                from gpiod.line import Direction, Value  # type: ignore

                chip_path = "/dev/gpiochip4" if os.path.exists("/dev/gpiochip4") else "/dev/gpiochip0"
                req = gpiod.request_lines(
                    chip_path,
                    consumer=f"libra-{self.label}-{self.bcm_pin}",
                    config={
                        self.bcm_pin: gpiod.LineSettings(
                            direction=Direction.OUTPUT,
                            output_value=Value.ACTIVE if initial_high else Value.INACTIVE,
                        )
                    },
                )
                self._obj = (req, Value)
                self.backend = "gpiod-v2"
                return
        except Exception:
            pass

        logger.warning(
            "Library GPIO (lgpio/gpiozero/gpiod) tidak tersedia untuk %s GPIO%d.",
            self.label,
            self.bcm_pin,
        )

    def write(self, high: bool) -> None:
        if self.backend.startswith("lgpio") and self._handle:
            lgpio, h = self._handle
            lgpio.gpio_write(h, self.bcm_pin, 1 if high else 0)
        elif self.backend == "gpiozero" and self._obj:
            self._obj.on() if high else self._obj.off()
        elif self.backend == "gpiod-v2" and self._obj:
            req, Value = self._obj
            req.set_value(self.bcm_pin, Value.ACTIVE if high else Value.INACTIVE)

    def pulse_reset(self, low_sec: float = 0.015, settle_sec: float = 0.05) -> None:
        if self.backend == "none":
            return
        self.write(False)
        time.sleep(low_sec)
        self.write(True)
        time.sleep(settle_sec)

    def close(self) -> None:
        try:
            if self.backend.startswith("lgpio") and self._handle:
                lgpio, h = self._handle
                lgpio.gpio_free(h, self.bcm_pin)
                lgpio.gpiochip_close(h)
            elif self.backend == "gpiozero" and self._obj:
                self._obj.close()
            elif self.backend == "gpiod-v2" and self._obj:
                req, _ = self._obj
                req.release()
        except Exception:
            pass
        finally:
            self._handle = None
            self._obj = None


# ======================================================================
# Driver MFRC522 Native untuk Raspberry Pi 5 (spidev + GpioOutputPin)
# ======================================================================

class MFRC522Pi5:
    """Driver ringan MFRC522 lewat spidev (tanpa RPi.GPIO) untuk Raspberry Pi 5."""

    # Register MFRC522 (NXP Datasheet)
    CommandReg = 0x01
    CommIEnReg = 0x02
    CommIrqReg = 0x04
    DivIrqReg = 0x05
    ErrorReg = 0x06
    Status2Reg = 0x08
    FIFODataReg = 0x09
    FIFOLevelReg = 0x0A
    ControlReg = 0x0C
    BitFramingReg = 0x0D
    ModeReg = 0x11
    TxControlReg = 0x14
    TxAutoReg = 0x15
    CRCResultRegM = 0x21
    CRCResultRegL = 0x22
    RFCfgReg = 0x26
    TModeReg = 0x2A
    TPrescalerReg = 0x2B
    TReloadRegH = 0x2C
    TReloadRegL = 0x2D
    VersionReg = 0x37

    # Perintah PCD
    PCD_IDLE = 0x00
    PCD_CALCCRC = 0x03
    PCD_TRANSCEIVE = 0x0C
    PCD_RESETPHASE = 0x0F

    # Perintah PICC (ISO14443A)
    PICC_REQA = 0x26
    PICC_WUPA = 0x52
    PICC_ANTICOLL_CL1 = 0x93
    PICC_ANTICOLL_CL2 = 0x95

    MI_OK = 0
    MI_NOTAGERR = 1
    MI_ERR = 2

    def __init__(
        self,
        name: str,
        bus: int = 0,
        device: int = 0,
        rst_gpio: Optional[int] = None,
        speed_hz: int = 1_000_000,
    ):
        import spidev  # type: ignore

        self.name = name
        self.bus = bus
        self.device = device
        self.rst_gpio = rst_gpio
        self.speed_hz = speed_hz
        self.rst = GpioOutputPin(rst_gpio, initial_high=True) if rst_gpio is not None else None

        self.spi = spidev.SpiDev()
        self.spi.open(bus, device)
        self.spi.max_speed_hz = speed_hz
        self.spi.mode = 0

        self.version: int = 0
        self.init_chip()

    def _write_reg(self, addr: int, val: int) -> None:
        self.spi.xfer2([(addr << 1) & 0x7E, val & 0xFF])

    def _read_reg(self, addr: int) -> int:
        res = self.spi.xfer2([((addr << 1) & 0x7E) | 0x80, 0x00])
        return res[1]

    def _set_bit_mask(self, reg: int, mask: int) -> None:
        self._write_reg(reg, self._read_reg(reg) | mask)

    def _clear_bit_mask(self, reg: int, mask: int) -> None:
        self._write_reg(reg, self._read_reg(reg) & (~mask & 0xFF))

    def init_chip(self) -> int:
        """Reset keras (via RST) + reset lunak + inisialisasi antena MFRC522."""
        if self.rst is not None:
            self.rst.pulse_reset()

        self._write_reg(self.CommandReg, self.PCD_RESETPHASE)
        time.sleep(0.05)

        # Timer internal ~25 ms
        self._write_reg(self.TModeReg, 0x8D)
        self._write_reg(self.TPrescalerReg, 0x3E)
        self._write_reg(self.TReloadRegL, 30)
        self._write_reg(self.TReloadRegH, 0)

        # 100% ASK & CRC preset 0x6363
        self._write_reg(self.TxAutoReg, 0x40)
        self._write_reg(self.ModeReg, 0x3D)

        # Maksimalkan gain penerima (48 dB) agar stiker RFID mudah terbaca
        self._write_reg(self.RFCfgReg, 0x70)

        self.antenna_on()
        self.version = self._read_reg(self.VersionReg)
        return self.version

    def is_chip_detected(self) -> bool:
        """True jika VersionReg bukan 0x00 atau 0xFF (menandakan SPI terhubung)."""
        return self.version not in (0x00, 0xFF)

    def antenna_on(self) -> None:
        if (self._read_reg(self.TxControlReg) & 0x03) != 0x03:
            self._set_bit_mask(self.TxControlReg, 0x03)

    def antenna_off(self) -> None:
        self._clear_bit_mask(self.TxControlReg, 0x03)

    def _transceive(self, send_data: List[int]) -> Tuple[int, List[int], int]:
        irq_en = 0x77
        wait_irq = 0x30  # RxIRq | IdleIRq

        self._write_reg(self.CommIEnReg, irq_en | 0x80)
        self._clear_bit_mask(self.CommIrqReg, 0x80)
        self._set_bit_mask(self.FIFOLevelReg, 0x80)  # Flush FIFO
        self._write_reg(self.CommandReg, self.PCD_IDLE)

        for b in send_data:
            self._write_reg(self.FIFODataReg, b)

        self._write_reg(self.CommandReg, self.PCD_TRANSCEIVE)
        self._set_bit_mask(self.BitFramingReg, 0x80)  # StartSend

        n = 0
        for _ in range(200):
            n = self._read_reg(self.CommIrqReg)
            if (n & 0x01) or (n & wait_irq):
                break
            time.sleep(0.0005)
        else:
            self._clear_bit_mask(self.BitFramingReg, 0x80)
            return self.MI_ERR, [], 0

        self._clear_bit_mask(self.BitFramingReg, 0x80)

        err = self._read_reg(self.ErrorReg)
        if err & 0x1B:  # BufferOvfl | CollErr | ParityErr | ProtocolErr
            return self.MI_ERR, [], 0

        status = self.MI_OK
        if n & irq_en & 0x01:
            status = self.MI_NOTAGERR

        fifo_len = self._read_reg(self.FIFOLevelReg)
        last_bits = self._read_reg(self.ControlReg) & 0x07
        if last_bits != 0:
            back_bits = (fifo_len - 1) * 8 + last_bits
        else:
            back_bits = fifo_len * 8

        fifo_len = max(0, min(fifo_len, 16))
        back_data = [self._read_reg(self.FIFODataReg) for _ in range(fifo_len)]
        return status, back_data, back_bits

    def _calculate_crc(self, data: List[int]) -> List[int]:
        self._clear_bit_mask(self.DivIrqReg, 0x04)
        self._set_bit_mask(self.FIFOLevelReg, 0x80)
        for b in data:
            self._write_reg(self.FIFODataReg, b)
        self._write_reg(self.CommandReg, self.PCD_CALCCRC)
        for _ in range(100):
            if self._read_reg(self.DivIrqReg) & 0x04:
                break
            time.sleep(0.0005)
        return [self._read_reg(self.CRCResultRegL), self._read_reg(self.CRCResultRegM)]

    def _anticoll(self, cascade_cmd: int) -> Optional[List[int]]:
        self._write_reg(self.BitFramingReg, 0x00)
        status, data, _ = self._transceive([cascade_cmd, 0x20])
        if status != self.MI_OK or len(data) != 5:
            return None
        bcc = data[0] ^ data[1] ^ data[2] ^ data[3]
        if bcc != data[4]:
            return None
        return data

    def _select_cl1(self, cl1_data: List[int]) -> bool:
        buf = [self.PICC_ANTICOLL_CL1, 0x70] + cl1_data
        buf += self._calculate_crc(buf)
        status, _, back_bits = self._transceive(buf)
        return status == self.MI_OK and back_bits == 0x18

    def read_uid(self) -> Optional[str]:
        """Memindai tag di atas reader. Mengembalikan UID hex kapital (mis. 'E6348005') atau None."""
        # Bersihkan status enkripsi Crypto1 bila ada
        self._clear_bit_mask(self.Status2Reg, 0x08)

        # WUPA (0x52) membangunkan tag baik dalam state IDLE maupun HALT
        self._write_reg(self.BitFramingReg, 0x07)
        status, _, back_bits = self._transceive([self.PICC_WUPA])
        if status != self.MI_OK or back_bits != 0x10:
            return None

        cl1 = self._anticoll(self.PICC_ANTICOLL_CL1)
        if not cl1:
            return None

        # Tag 7-byte UID (mis. NTAG213/Ultralight): byte pertama = 0x88 (Cascade Tag)
        if cl1[0] == 0x88:
            if self._select_cl1(cl1):
                cl2 = self._anticoll(self.PICC_ANTICOLL_CL2)
                if cl2:
                    uid_bytes = cl1[1:4] + cl2[0:4]
                    return "".join(f"{b:02X}" for b in uid_bytes)
            return None

        # Standar Mifare Classic 4-byte UID (cocok dengan format DB: E6348005, C7BD7F05)
        uid_bytes = cl1[0:4]
        return "".join(f"{b:02X}" for b in uid_bytes)

    def close(self) -> None:
        try:
            self.antenna_off()
        except Exception:
            pass
        try:
            self.spi.close()
        except Exception:
            pass
        if self.rst is not None:
            self.rst.close()


# ======================================================================
# LED Controller WS2812B via Pi5Neo (SPI1 /dev/spidev1.0)
# ======================================================================

class LedController:
    """Kontroler 6 LED WS2812B (D1-D6) non-blocking dengan fallback Mock."""

    def __init__(
        self,
        spi_device: str = "/dev/spidev1.0",
        num_leds: int = 6,
        brightness: float = 0.65,
        mode: str = "auto",
    ):
        self.spi_device = spi_device
        self.num_leds = num_leds
        self.brightness = max(0.05, min(1.0, brightness))
        self.mode = "mock"
        self.init_error: Optional[str] = None
        self._neo = None
        self._lock = threading.Lock()
        self._anim_token = 0
        self._pixels: List[Tuple[int, int, int]] = [COLOR_OFF] * num_leds

        if mode != "mock":
            self._init_pi5neo(strict=(mode == "rpi"))

    def _init_pi5neo(self, strict: bool) -> None:
        if not os.path.exists(self.spi_device):
            self.init_error = (
                f"{self.spi_device} tidak ditemukan. "
                "Tambahkan 'dtoverlay=spi1-1cs' di /boot/firmware/config.txt lalu reboot."
            )
            if strict:
                raise RuntimeError(self.init_error)
            logger.warning("[LED] Fallback ke mode MOCK: %s", self.init_error)
            return

        try:
            from pi5neo import EPixelType, Pi5Neo  # type: ignore

            neo = Pi5Neo(
                spi_device=self.spi_device,
                num_leds=self.num_leds,
                spi_speed_khz=800,
                pixel_type=EPixelType.GRB,
                quiet_mode=True,
            )
            # Pastikan fd SPI benar-benar terbuka
            if neo.spi.fileno() < 0:
                raise RuntimeError(f"Gagal membuka {self.spi_device}")
            self._neo = neo
            self.mode = "rpi"
            logger.info("[LED] Pi5Neo aktif di %s (%d LED, brightness=%.0f%%)", self.spi_device, self.num_leds, self.brightness * 100)
        except Exception as exc:
            self.init_error = str(exc)
            if strict:
                raise
            logger.warning("[LED] Fallback ke mode MOCK (%s)", exc)

    def _scale(self, rgb: Tuple[int, int, int]) -> Tuple[int, int, int]:
        return (
            int(rgb[0] * self.brightness),
            int(rgb[1] * self.brightness),
            int(rgb[2] * self.brightness),
        )

    def _flush_locked(self) -> None:
        if self._neo is None:
            return
        for idx, rgb in enumerate(self._pixels):
            r, g, b = self._scale(rgb)
            self._neo.set_led_color(idx, r, g, b)
        # Latch WS2812B hanya butuh >= 50 us; 2 ms sudah sangat aman dan rendah latensi
        self._neo.update_strip(sleep_duration=0.002)

    def _set_indices_locked(self, indices: List[int], color: Tuple[int, int, int], clear_others: bool = True) -> None:
        if clear_others:
            self._pixels = [COLOR_OFF] * self.num_leds
        for idx in indices:
            if 0 <= idx < self.num_leds:
                self._pixels[idx] = color
        self._flush_locked()

    def _next_token_locked(self) -> int:
        self._anim_token += 1
        return self._anim_token

    def _run_sequence(self, steps: List[Tuple[List[int], Tuple[int, int, int], float]]) -> None:
        """Jalankan urutan (indices, color, duration_sec) secara non-blocking."""
        with self._lock:
            token = self._next_token_locked()

        def worker() -> None:
            for indices, color, duration in steps:
                with self._lock:
                    if token != self._anim_token:
                        return
                    self._set_indices_locked(indices, color, clear_others=True)
                if duration > 0:
                    deadline = time.monotonic() + duration
                    while time.monotonic() < deadline:
                        with self._lock:
                            if token != self._anim_token:
                                return
                        time.sleep(0.03)

        threading.Thread(target=worker, daemon=True, name="libra-led-anim").start()

    # --- API Publik untuk Event LIBRA-TWIN ---

    def clear(self) -> None:
        with self._lock:
            self._next_token_locked()
            self._pixels = [COLOR_OFF] * self.num_leds
            self._flush_locked()

    def set_single(self, index: int, color: Tuple[int, int, int]) -> None:
        with self._lock:
            self._next_token_locked()
            self._set_indices_locked([index], color, clear_others=True)

    def fill(self, color: Tuple[int, int, int]) -> None:
        with self._lock:
            self._next_token_locked()
            self._pixels = [color] * self.num_leds
            self._flush_locked()

    def show_searching(self, comp: str) -> None:
        """Menyalakan kuning solid pada kompartemen tujuan."""
        idx = COMPARTMENT_LED_INDEX.get(comp.upper())
        if idx is None:
            return
        self.set_single(idx, COLOR_SEARCH)

    def show_verified(self, comp: str, hold_sec: float = 1.8) -> None:
        """Hijau sebentar lalu padam setelah buku target terverifikasi."""
        idx = COMPARTMENT_LED_INDEX.get(comp.upper())
        if idx is None:
            self.clear()
            return
        self._run_sequence([
            ([idx], COLOR_OK, hold_sec),
            ([], COLOR_OFF, 0.0),
        ])

    def show_wrong_book(self, target_comp: str) -> None:
        """Kedip merah 3x lalu kembali kuning menyala pada kompartemen tujuan."""
        idx = COMPARTMENT_LED_INDEX.get(target_comp.upper())
        if idx is None:
            return
        self._run_sequence([
            ([idx], COLOR_ERR, 0.18),
            ([], COLOR_OFF, 0.12),
            ([idx], COLOR_ERR, 0.18),
            ([], COLOR_OFF, 0.12),
            ([idx], COLOR_ERR, 0.18),
            ([], COLOR_OFF, 0.12),
            ([idx], COLOR_SEARCH, 0.0),
        ])

    def show_returned(self, comp: str, hold_sec: float = 1.5) -> None:
        """Hijau singkat untuk konfirmasi pengembalian buku."""
        idx = COMPARTMENT_LED_INDEX.get(comp.upper())
        if idx is None:
            return
        self._run_sequence([
            ([idx], COLOR_OK, hold_sec),
            ([], COLOR_OFF, 0.0),
        ])

    def show_direct_borrow(self, comp: str, hold_sec: float = 1.5) -> None:
        """Biru/Cyan singkat untuk konfirmasi pinjam langsung saat idle."""
        idx = COMPARTMENT_LED_INDEX.get(comp.upper())
        if idx is None:
            return
        self._run_sequence([
            ([idx], COLOR_BORROW, hold_sec),
            ([], COLOR_OFF, 0.0),
        ])

    def show_unknown_tag(self, reader_name: str, restore_comp: Optional[str] = None) -> None:
        """Kedip merah 2x pada rak tempat tag tak dikenal di-tap, lalu pulihkan kondisi."""
        indices = SHELF_LED_INDICES.get(reader_name.upper(), list(range(self.num_leds)))
        steps: List[Tuple[List[int], Tuple[int, int, int], float]] = [
            (indices, COLOR_ERR, 0.18),
            ([], COLOR_OFF, 0.12),
            (indices, COLOR_ERR, 0.18),
            ([], COLOR_OFF, 0.12),
        ]
        if restore_comp and restore_comp.upper() in COMPARTMENT_LED_INDEX:
            steps.append(([COMPARTMENT_LED_INDEX[restore_comp.upper()]], COLOR_SEARCH, 0.0))
        else:
            steps.append(([], COLOR_OFF, 0.0))
        self._run_sequence(steps)

    def get_state(self) -> Dict[str, object]:
        with self._lock:
            return {
                "mode": self.mode,
                "spi_device": self.spi_device,
                "brightness": self.brightness,
                "error": self.init_error,
                "pixels": [
                    {"comp": comp, "index": idx, "rgb": list(self._pixels[idx])}
                    for comp, idx in COMPARTMENT_LED_INDEX.items()
                    if idx < self.num_leds
                ],
            }

    def close(self) -> None:
        self.clear()
        if self._neo is not None:
            try:
                self._neo.close()
            except Exception:
                pass
            self._neo = None


# ======================================================================
# Dual RC522 Polling Manager (Mode Tap dengan Anti-Double-Tap)
# ======================================================================

class DualRfidManager:
    """Mengelola 2 reader RC522 di SPI0 secara bergantian (bebas konflik)."""

    def __init__(
        self,
        on_tap: Optional[Callable[[str, str], None]] = None,
        readers_cfg: Optional[List[dict]] = None,
        mode: str = "auto",
        speed_hz: int = 1_000_000,
        cooldown_sec: float = 2.0,
        release_sec: float = 0.6,
    ):
        self.on_tap = on_tap
        self.readers_cfg = readers_cfg or DEFAULT_RFID_READERS
        self.speed_hz = speed_hz
        self.cooldown_sec = cooldown_sec
        self.release_sec = release_sec

        self.mode = "mock"
        self.init_error: Optional[str] = None
        self.readers: List[MFRC522Pi5] = []
        self.reader_status: Dict[str, dict] = {}

        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        # State anti-double-tap per reader
        self._present_uid: Dict[str, Optional[str]] = {}
        self._last_seen: Dict[str, float] = {}
        self._last_trigger: Dict[Tuple[str, str], float] = {}

        if mode != "mock":
            self._init_readers(strict=(mode == "rpi"))

    def _init_readers(self, strict: bool) -> None:
        try:
            import spidev  # noqa: F401
        except ImportError as exc:
            self.init_error = f"Modul spidev belum terinstal ({exc}). Jalankan: pip install spidev lgpio"
            if strict:
                raise RuntimeError(self.init_error)
            logger.warning("[RFID] Fallback ke mode MOCK: %s", self.init_error)
            return

        active_any = False
        for cfg in self.readers_cfg:
            name = cfg["name"]
            bus = int(cfg["bus"])
            dev = int(cfg["device"])
            rst = cfg.get("rst_gpio")
            dev_path = f"/dev/spidev{bus}.{dev}"

            if not os.path.exists(dev_path):
                self.reader_status[name] = {
                    "ok": False,
                    "device": dev_path,
                    "rst_gpio": rst,
                    "error": f"{dev_path} tidak ditemukan",
                }
                continue

            try:
                rdr = MFRC522Pi5(
                    name=name,
                    bus=bus,
                    device=dev,
                    rst_gpio=rst,
                    speed_hz=self.speed_hz,
                )
                detected = rdr.is_chip_detected()
                self.readers.append(rdr)
                self._present_uid[name] = None
                self._last_seen[name] = 0.0
                self.reader_status[name] = {
                    "ok": detected,
                    "device": dev_path,
                    "rst_gpio": rst,
                    "rst_backend": rdr.rst.backend if rdr.rst else "none",
                    "version": f"0x{rdr.version:02X}",
                    "note": "chip terdeteksi" if detected else "VersionReg 0x00/0xFF (cek wiring 3.3V/SPI)",
                }
                active_any = True
                logger.info(
                    "[RFID] %s (%s, RST=GPIO%s) -> VersionReg=0x%02X (%s)",
                    name, dev_path, rst, rdr.version,
                    "OK" if detected else "TIDAK TERDETEKSI",
                )
            except Exception as exc:
                self.reader_status[name] = {
                    "ok": False,
                    "device": dev_path,
                    "rst_gpio": rst,
                    "error": str(exc),
                }
                logger.warning("[RFID] Gagal init %s (%s): %s", name, dev_path, exc)

        if active_any:
            self.mode = "rpi"
        elif strict:
            raise RuntimeError(f"Tidak ada reader RC522 yang berhasil dibuka: {self.reader_status}")
        else:
            self.init_error = "Tidak ada device SPI0 RC522 yang aktif"
            logger.warning("[RFID] Fallback ke mode MOCK")

    def start(self) -> None:
        if not self.readers or self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, daemon=True, name="libra-rfid-poll")
        self._thread.start()
        logger.info("[RFID] Polling Mode Tap dimulai (%d reader)", len(self.readers))

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            for rdr in self.readers:
                if self._stop_event.is_set():
                    break
                try:
                    uid = rdr.read_uid()
                except Exception as exc:
                    logger.debug("[RFID] Error baca %s: %s", rdr.name, exc)
                    uid = None

                now = time.monotonic()
                if uid:
                    self._last_seen[rdr.name] = now
                    prev = self._present_uid.get(rdr.name)
                    if uid != prev:
                        key = (rdr.name, uid)
                        last_t = self._last_trigger.get(key, 0.0)
                        if (now - last_t) >= self.cooldown_sec:
                            self._present_uid[rdr.name] = uid
                            self._last_trigger[key] = now
                            logger.info("[RFID TAP] %s -> UID=%s", rdr.name, uid)
                            if self.on_tap is not None:
                                try:
                                    self.on_tap(uid, rdr.name)
                                except Exception as exc:
                                    logger.error("[RFID] Callback error: %s", exc)
                else:
                    # Lepas state present hanya jika kartu benar-benar dijauhkan > release_sec
                    if self._present_uid.get(rdr.name) is not None:
                        if (now - self._last_seen.get(rdr.name, 0.0)) >= self.release_sec:
                            self._present_uid[rdr.name] = None

                time.sleep(0.025)

    def get_state(self) -> Dict[str, object]:
        return {
            "mode": self.mode,
            "error": self.init_error,
            "cooldown_sec": self.cooldown_sec,
            "readers": self.reader_status,
        }

    def close(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        for rdr in self.readers:
            rdr.close()
        self.readers.clear()


# ======================================================================
# Kontrol Active Buzzer (GPIO27 / Pin 13)
# ======================================================================

class BuzzerController:
    """Kontrol non-blocking Active Buzzer untuk umpan balik suara LIBRA-TWIN."""

    def __init__(self, gpio_pin: Optional[int] = DEFAULT_BUZZER_GPIO, mode: str = "auto"):
        self.gpio_pin = gpio_pin
        self.mode = "mock"
        self.init_error: Optional[str] = None
        self._pin: Optional[GpioOutputPin] = None
        self._lock = threading.Lock()
        self._pattern_token = 0
        self._is_on = False
        self._last_pattern: str = "idle"

        if gpio_pin is None or gpio_pin < 0:
            self.mode = "disabled"
            return

        if mode != "mock":
            self._init_hardware(strict=(mode == "rpi"))

    def _init_hardware(self, strict: bool) -> None:
        assert self.gpio_pin is not None
        pin = GpioOutputPin(self.gpio_pin, initial_high=False, label="buzzer")
        if pin.backend != "none":
            self._pin = pin
            self.mode = "rpi"
            logger.info("[BUZZER] Active Buzzer aktif di GPIO%d (backend=%s)", self.gpio_pin, pin.backend)
            return

        self.init_error = f"Library GPIO (lgpio/gpiozero/gpiod) belum tersedia untuk GPIO{self.gpio_pin}"
        if strict:
            raise RuntimeError(self.init_error)
        logger.warning("[BUZZER] Fallback ke mode MOCK: %s", self.init_error)

    def _set_output_locked(self, on: bool) -> None:
        self._is_on = on
        if self._pin is not None:
            try:
                self._pin.write(on)
            except Exception as exc:
                logger.warning("[BUZZER] Gagal tulis GPIO%s: %s", self.gpio_pin, exc)

    def _next_token_locked(self) -> int:
        self._pattern_token += 1
        return self._pattern_token

    def play_pattern(self, steps: List[Tuple[bool, float]], name: str = "custom") -> None:
        """Jalankan pola (on_bool, duration_sec) secara non-blocking."""
        if self.mode == "disabled":
            return
        with self._lock:
            token = self._next_token_locked()
            self._last_pattern = name

        def worker() -> None:
            try:
                for is_on, duration in steps:
                    with self._lock:
                        if token != self._pattern_token:
                            return
                        self._set_output_locked(is_on)
                    if duration > 0:
                        deadline = time.monotonic() + duration
                        while time.monotonic() < deadline:
                            with self._lock:
                                if token != self._pattern_token:
                                    return
                            time.sleep(0.015)
                with self._lock:
                    if token == self._pattern_token:
                        self._set_output_locked(False)
            except Exception:
                with self._lock:
                    self._set_output_locked(False)

        threading.Thread(target=worker, daemon=True, name="libra-buzzer").start()

    def off(self) -> None:
        with self._lock:
            self._next_token_locked()
            self._set_output_locked(False)

    def beep_locate(self) -> None:
        """1x bunyi sangat singkat saat pencarian buku dimulai."""
        self.play_pattern([(True, 0.06)], name="locate")

    def beep_verified(self) -> None:
        """2x bunyi konfirmasi saat buku target terverifikasi."""
        self.play_pattern([(True, 0.08), (False, 0.07), (True, 0.14)], name="verified")

    def beep_ok(self) -> None:
        """1x bunyi singkat saat pinjam langsung / pengembalian."""
        self.play_pattern([(True, 0.12)], name="ok")

    def beep_wrong_book(self) -> None:
        """3x bunyi peringatan saat buku yang di-tap salah."""
        self.play_pattern(
            [(True, 0.14), (False, 0.10), (True, 0.14), (False, 0.10), (True, 0.22)],
            name="wrong_book",
        )

    def beep_unknown(self) -> None:
        """2x bunyi pendek saat tag RFID tak dikenal."""
        self.play_pattern([(True, 0.12), (False, 0.10), (True, 0.12)], name="unknown")

    def get_state(self) -> Dict[str, object]:
        with self._lock:
            return {
                "mode": self.mode,
                "gpio": self.gpio_pin,
                "backend": self._pin.backend if self._pin else "none",
                "active": self._is_on,
                "last_pattern": self._last_pattern,
                "error": self.init_error,
            }

    def close(self) -> None:
        self.off()
        if self._pin is not None:
            self._pin.close()
            self._pin = None


# ======================================================================
# Facade HardwareManager (dipakai langsung oleh main.py)
# ======================================================================

class HardwareManager:
    """Menyatukan kontrol LED WS2812B, Dual RFID RC522, & Active Buzzer untuk FastAPI."""

    def __init__(self, on_rfid_tap: Optional[Callable[[str, str], None]] = None):
        mode = os.getenv("LIBRA_HW_MODE", "auto").strip().lower()
        led_spi = os.getenv("LIBRA_LED_SPI", "/dev/spidev1.0").strip()
        led_count = int(os.getenv("LIBRA_LED_COUNT", "6"))
        led_brightness = float(os.getenv("LIBRA_LED_BRIGHTNESS", "0.65"))
        rfid_bus = int(os.getenv("LIBRA_RFID_BUS", "0"))
        rfid_speed = int(os.getenv("LIBRA_RFID_SPEED_HZ", "1000000"))
        rfid_cooldown = float(os.getenv("LIBRA_RFID_COOLDOWN", "2.0"))
        buzzer_raw = os.getenv("LIBRA_BUZZER_GPIO", str(DEFAULT_BUZZER_GPIO)).strip().lower()
        buzzer_gpio = None if buzzer_raw in ("", "none", "off") else int(buzzer_raw)

        readers_cfg = [
            {**cfg, "bus": rfid_bus} for cfg in DEFAULT_RFID_READERS
        ]

        self.led = LedController(
            spi_device=led_spi,
            num_leds=led_count,
            brightness=led_brightness,
            mode=mode,
        )
        self.rfid = DualRfidManager(
            on_tap=on_rfid_tap,
            readers_cfg=readers_cfg,
            mode=mode,
            speed_hz=rfid_speed,
            cooldown_sec=rfid_cooldown,
        )
        self.buzzer = BuzzerController(
            gpio_pin=buzzer_gpio,
            mode=mode,
        )

    def start(self) -> None:
        self.led.clear()
        self.buzzer.off()
        self.rfid.start()

    def status(self) -> Dict[str, object]:
        return {
            "led": self.led.get_state(),
            "rfid": self.rfid.get_state(),
            "buzzer": self.buzzer.get_state(),
        }

    def close(self) -> None:
        self.rfid.close()
        self.buzzer.close()
        self.led.close()
