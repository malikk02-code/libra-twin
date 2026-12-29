import asyncio
import json
import logging
import os
import socket
import sqlite3
import subprocess
import time
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mqtt_hardware import MqttHardwareManager
import ai_engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("libra_twin")

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "libra_twin.db")
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

INITIAL_BOOKS = [
    (0, "A1", "Laskar Pelangi", "Andrea Hirata", "Novel", "#b84a27", "BK-1000", "E6348005", 0),
    (1, "A1", "Bumi Manusia", "Pramoedya A. Toer", "Novel", "#7a3b2e", "BK-1037", "04A1B201", 0),
    (2, "A1", "Filosofi Teras", "Henry Manampiring", "Filsafat", "#2f6f6a", "BK-1074", "04A1B202", 0),
    (3, "A1", "Atomic Habits", "James Clear", "Pengembangan Diri", "#b47318", "BK-1111", "04A1B203", 0),
    (4, "A2", "Algoritma dan Pemrograman", "Rinaldi Munir", "Teknologi", "#2c4c74", "BK-1148", "04A1B204", 0),
    (5, "A2", "Sistem Digital", "Morris Mano", "Teknik", "#366758", "BK-1185", "04A1B205", 0),
    (6, "A2", "Mikroprosesor", "Barry Brey", "Teknik", "#6e4268", "BK-1222", "04A1B206", 0),
    (7, "A1", "Sapiens", "Yuval Noah Harari", "Sejarah", "#9c6830", "BK-1259", "04A1B207", 0),
    (8, "A1", "Cantik Itu Luka", "Eka Kurniawan", "Novel", "#8b3333", "BK-1296", "04A1B208", 0),
    (9, "A1", "Negeri 5 Menara", "Ahmad Fuadi", "Novel", "#2e6d94", "BK-1333", "04A1B209", 0),
    (10, "A2", "Clean Code", "Robert C. Martin", "Teknologi", "#263b52", "BK-1370", "C7BD7F05", 0),
    (11, "A2", "Embedded Systems", "Jonathan Valvano", "Teknik", "#4c6e32", "BK-1407", "04A1B20B", 0),
    (12, "A2", "Internet of Things", "Rajkumar Buyya", "Teknologi", "#914928", "BK-1444", "04A1B20C", 0),
    (13, "A2", "Basis Data", "Fathansyah", "Teknologi", "#4f4078", "BK-1481", "04A1B20D", 0),
    (14, "A1", "Pengantar Ekonomi", "N. Gregory Mankiw", "Ekonomi", "#8a5d29", "BK-1518", "04A1B20E", 0),
    (15, "A1", "Psikologi Sosial", "Shelley Taylor", "Psikologi", "#733659", "BK-1555", "04A1B20F", 0),
    (16, "A1", "Pancasila", "Kaelan", "Sosial", "#335e50", "BK-1592", "04A1B210", 0),
    (17, "A2", "Fisika Dasar", "David Halliday", "Sains", "#27537a", "BK-1629", "04A1B211", 0),
    (18, "A2", "Kalkulus", "James Stewart", "Matematika", "#7d3528", "BK-1666", "04A1B212", 0),
    (19, "A2", "Kimia Dasar", "Raymond Chang", "Sains", "#4e6b29", "BK-1703", "04A1B213", 0),
]

# Metadata editorial bawaan (diisi otomatis untuk buku yang belum punya sinopsis/halaman 1)
BOOK_METADATA_DEFAULTS: Dict[str, Dict[str, str]] = {
    "Laskar Pelangi": {
        "publisher": "Bentang Pustaka", "year": "2005",
        "synopsis": "Kisah persahabatan sepuluh anak di Pulau Belitong yang berjuang mempertahankan sekolah dasar Muhammadiyah mereka dengan penuh harapan dan kecerdasan.",
        "page1_title": "Bab 1: Sepuluh Murid Baru",
        "page1_text": "Pagi itu, waktu aku masih kecil, aku duduk di bangku panjang di depan sebuah kelas. Sebatang pohon filicium tua yang rindang meneduhi kami dari matahari Belitong.",
    },
    "Bumi Manusia": {
        "publisher": "Lentera Dipantara", "year": "1980",
        "synopsis": "Perjalanan Minke, pemuda pribumi terpelajar di era Hindia Belanda, yang bergulat dengan cinta, keadilan, dan martabat manusia di tengah sistem kolonial.",
        "page1_title": "Bab 1: Catatan Awal Minke",
        "page1_text": "Orang memanggilku Minke. Namaku sendiri bukan itu, tapi biarlah catatan ini dimulai dari hari pertama ketika aku menyadari dunia jauh lebih luas dari dinding sekolah.",
    },
    "Filosofi Teras": {
        "publisher": "Penerbit Buku Kompas", "year": "2018",
        "synopsis": "Pengantar praktis filsafat Stoikisme Yunani-Romawi kuno untuk menghadapi kecemasan, stres, dan emosi negatif dalam kehidupan modern sehari-hari.",
        "page1_title": "Bab 1: Survei Khawatir Nasional",
        "page1_text": "Pernahkah kamu merasa cemas memikirkan hal-hal yang sebenarnya berada di luar kendalimu? Lebih dari dua ribu tahun lalu, para filsuf Stoa sudah merumuskan penawarnya.",
    },
    "Atomic Habits": {
        "publisher": "Gramedia Pustaka Utama", "year": "2019",
        "synopsis": "Panduan berbasis riset tentang bagaimana perubahan kecil sebesar 1% setiap hari dapat berakumulasi membentuk kebiasaan positif yang luar biasa.",
        "page1_title": "Bab 1: Kekuatan Mengejutkan Kebiasaan Kecil",
        "page1_text": "Perubahan kecil sering tampak tidak berdampak hingga kamu melewati ambang kritis. Seperti es batu yang baru mencair tepat saat suhu menyentuh titik nol derajat.",
    },
    "Algoritma dan Pemrograman": {
        "publisher": "Informatika Bandung", "year": "2016",
        "synopsis": "Buku teks fundamental yang membahas perancangan algoritma, struktur kontrol, rekursi, hingga analisis kompleksitas dalam bahasa pemrograman modern.",
        "page1_title": "Bab 1: Apa Itu Algoritma?",
        "page1_text": "Setiap program komputer yang andal berawal dari langkah-langkah logis yang terstruktur, terukur, dan pasti berhenti pada solusi yang benar.",
    },
    "Sistem Digital": {
        "publisher": "Pearson Education", "year": "2018",
        "synopsis": "Referensi klasik perancangan gerbang logika, aljabar Boolean, rangkaian kombinasional, sekuensial, register, hingga arsitektur memori digital.",
        "page1_title": "Bab 1: Sistem Bilangan & Kode Biner",
        "page1_text": "Di balik layar komputer modern yang kompleks, seluruh informasi—teks, citra, maupun suara—direpresentasikan secara presisi melalui dua keadaan: 0 dan 1.",
    },
    "Mikroprosesor": {
        "publisher": "Prentice Hall", "year": "2014",
        "synopsis": "Membahas arsitektur mikroprosesor, pemrograman bahasa rakitan, manajemen memori, interupsi, serta teknik antarmuka perangkat keras I/O secara mendalam.",
        "page1_title": "Bab 1: Pengantar Mikroprosesor & Antarmuka",
        "page1_text": "Mikroprosesor berperan sebagai pusat komputasi yang mengeksekusi instruksi dari memori sekaligus berkomunikasi dengan sensor dan aktuator melalui bus antarmuka.",
    },
    "Sapiens": {
        "publisher": "Kepustakaan Populer Gramedia", "year": "2017",
        "synopsis": "Riwayat singkat umat manusia mulai dari Revolusi Kognitif 70.000 tahun silam, Revolusi Pertanian, hingga era sains dan teknologi global.",
        "page1_title": "Bab 1: Hewan yang Tidak Penting",
        "page1_text": "Sekitar 13,5 miliar tahun lalu, materi, energi, waktu, dan ruang bermula dalam peristiwa Dentuman Besar. Kisah kita dimulai jauh setelah bintang-bintang terbentuk.",
    },
    "Cantik Itu Luka": {
        "publisher": "Gramedia Pustaka Utama", "year": "2002",
        "synopsis": "Epik realisme magis yang mengisahkan Dewi Ayu dan keturunannya melintasi sejarah panjang Indonesia dari masa kolonial hingga pascakemerdekaan.",
        "page1_title": "Bab 1: Bangkit dari Kubur",
        "page1_text": "Suatu sore di hari akhir pekan bulan Maret, Dewi Ayu bangkit dari kuburan setelah dua puluh satu tahun kematian, membuat seantero kota tertegun.",
    },
    "Negeri 5 Menara": {
        "publisher": "Gramedia Pustaka Utama", "year": "2009",
        "synopsis": "Kisah Alif dan lima sahabatnya di Pondok Madani yang menggantungkan mimpi besar mereka di bawah menara masjid dengan mantra Man Jadda Wajada.",
        "page1_title": "Bab 1: Mantra Man Jadda Wajada",
        "page1_text": "Siapa yang bersungguh-sungguh pasti akan berhasil. Kalimat sederhana di papan tulis hari pertama itu perlahan mengubah cara pandang kami terhadap masa depan.",
    },
    "Clean Code": {
        "publisher": "Prentice Hall", "year": "2008",
        "synopsis": "Panduan praktis menulis kode perangkat lunak yang bersih, mudah dibaca, teruji, dan mudah dipelihara oleh tim rekayasa profesional.",
        "page1_title": "Bab 1: Clean Code",
        "page1_text": "Kode yang buruk bisa saja berjalan hari ini, tetapi ia akan memperlambat seluruh tim besok. Menulis kode yang bersih adalah bentuk kepedulian terhadap pembaca berikutnya.",
    },
    "Embedded Systems": {
        "publisher": "Arm Education Media", "year": "2017",
        "synopsis": "Pendekatan terpadu perancangan sistem tertanam real-time meliputi mikrokontroler, GPIO, SPI, I2C, interupsi, dan antarmuka perangkat fisik.",
        "page1_title": "Bab 1: Pengenalan Sistem Tertanam",
        "page1_text": "Sistem tertanam menggabungkan mikrokontroler dan perangkat lunak khusus di dalam objek fisik agar mampu merespons lingkungan secara cepat dan andal.",
    },
    "Internet of Things": {
        "publisher": "Morgan Kaufmann", "year": "2016",
        "synopsis": "Mengulas prinsip, arsitektur protokol (MQTT, HTTP, CoAP), edge computing, sensor pintar, hingga integrasi cloud dan digital twin pada ekosistem IoT.",
        "page1_title": "Bab 1: Ekosistem Internet of Things",
        "page1_text": "Ketika sensor fisik, mikrokontroler nirkabel, dan aplikasi web saling terhubung dalam satu jaringan data, ruang fisik dan ruang digital mulai saling mencerminkan.",
    },
    "Basis Data": {
        "publisher": "Informatika Bandung", "year": "2018",
        "synopsis": "Konsep lengkap pemodelan data relasional, diagram ER, normalisasi, bahasa kueri SQL, hingga optimasi penyimpanan basis data modern.",
        "page1_title": "Bab 1: Konsep Dasar Basis Data",
        "page1_text": "Basis data bukan sekadar kumpulan tabel, melainkan fondasi terstruktur yang menjaga konsistensi, kecepatan pencarian, dan keakuratan informasi sebuah sistem.",
    },
    "Pengantar Ekonomi": {
        "publisher": "Salemba Empat", "year": "2018",
        "synopsis": "Memperkenalkan sepuluh prinsip dasar ekonomi mikro dan makro, mekanisme pasar, inflasi, serta pengambilan keputusan berbasis insentif.",
        "page1_title": "Bab 1: Sepuluh Prinsip Ekonomi",
        "page1_text": "Kata ekonomi berasal dari bahasa Yunani oikonomos yang berarti pengelola rumah tangga—karena seperti rumah tangga, masyarakat harus mengelola sumber daya yang terbatas.",
    },
    "Psikologi Sosial": {
        "publisher": "Kencana Prenada", "year": "2015",
        "synopsis": "Kajian ilmiah tentang bagaimana pikiran, perasaan, dan perilaku individu dipengaruhi oleh kehadiran nyata maupun imajiner orang lain.",
        "page1_title": "Bab 1: Memahami Perilaku Sosial",
        "page1_text": "Setiap hari kita menafsirkan ekspresi wajah, membentuk kesan pertama, dan menyesuaikan sikap dalam kelompok—itulah ruang kerja utama psikologi sosial.",
    },
    "Pancasila": {
        "publisher": "Paradigma Yogyakarta", "year": "2016",
        "synopsis": "Kajian historis, yuridis, dan filosofis mengenai nilai-nilai dasar Pancasila sebagai pandangan hidup serta dasar negara Republik Indonesia.",
        "page1_title": "Bab 1: Landasan Filosofis Pancasila",
        "page1_text": "Pancasila digali dari nilai luhur kebudayaan bangsa sendiri sebagai titik temu yang mempersatukan keberagaman dalam kehidupan bermasyarakat dan bernegara.",
    },
    "Fisika Dasar": {
        "publisher": "Erlangga", "year": "2015",
        "synopsis": "Membahas mekanika, gelombang, termodinamika, listrik-magnet, dan optika dengan contoh soal terapan untuk mahasiswa sains dan teknik.",
        "page1_title": "Bab 1: Pengukuran & Besaran Fisika",
        "page1_text": "Fisika bertumpu pada pengukuran yang teliti. Sebelum merumuskan hukum gerak atau kelistrikan, kita memerlukan satuan standar yang disepakati bersama.",
    },
    "Kalkulus": {
        "publisher": "Cengage Learning", "year": "2016",
        "synopsis": "Pembahasan komprehensif mengenai limit, turunan, integral, deret tak hingga, serta penerapannya dalam pemodelan sains dan rekayasa.",
        "page1_title": "Bab 1: Fungsi dan Model Matematika",
        "page1_text": "Kalkulus adalah bahasa matematika untuk perubahan—dari laju pertumbuhan populasi hingga lintasan satelit dan respons sinyal elektronik.",
    },
    "Kimia Dasar": {
        "publisher": "Erlangga", "year": "2014",
        "synopsis": "Konsep inti stoikiometri, struktur atom, ikatan kimia, reaksi larutan, kesetimbangan, dan termokimia yang disajikan secara sistematis.",
        "page1_title": "Bab 1: Materi dan Perubahan Kimia",
        "page1_text": "Ilmu kimia sering disebut sebagai ilmu pusat karena pemahamannya tentang atom dan molekul menjembatani fisika, biologi, dan rekayasa material.",
    },
}


class _LegacyRpiAdapter:
    """Adapter opsional jika pengguna ingin kembali ke mode direct wiring Pi 5 (LIBRA_HW_MODE=rpi/mock)."""

    def __init__(self, on_rfid_tap):
        from hardware import HardwareManager

        self._hw = HardwareManager(on_rfid_tap=on_rfid_tap)

    def start(self) -> None:
        self._hw.start()

    def on_search(self, comp: str, uid: str = "", title: str = "", rgb: Optional[list] = None, effect: str = "solid") -> None:
        self._hw.led.show_searching(comp)
        self._hw.buzzer.beep_locate()

    def on_verified(self, comp: str, hold_ms: int = 1800) -> None:
        self._hw.led.show_verified(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_verified()

    def on_wrong_book(self, target_comp: str, rgb: Optional[list] = None, effect: str = "solid") -> None:
        self._hw.led.show_wrong_book(target_comp)
        self._hw.buzzer.beep_wrong_book()

    def on_returned(self, comp: str, hold_ms: int = 1500) -> None:
        self._hw.led.show_returned(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_ok()

    def on_direct_borrow(self, comp: str, hold_ms: int = 1500) -> None:
        self._hw.led.show_direct_borrow(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_ok()

    def on_unknown_tag(self, reader: str, restore_comp: Optional[str] = None, rgb: Optional[list] = None, effect: str = "solid") -> None:
        self._hw.led.show_unknown_tag(reader, restore_comp=restore_comp)
        self._hw.buzzer.beep_unknown()

    def on_clear(self, comp: Optional[str] = None) -> None:
        self._hw.led.clear()
        self._hw.buzzer.off()

    def send_test(self, action: str = "test_led", target_node: Optional[str] = None) -> bool:
        if action == "test_buzzer":
            self._hw.buzzer.beep_verified()
            return True
        if action == "clear":
            self.on_clear()
            return True
        self._hw.led.show_verified("A1", hold_sec=1.5)
        return True

    def status(self) -> dict:
        return {"mode": "rpi-legacy", **self._hw.status()}

    def close(self) -> None:
        self._hw.close()


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS books (
            id INTEGER PRIMARY KEY,
            comp TEXT,
            title TEXT,
            author TEXT,
            cat TEXT,
            color TEXT,
            code TEXT,
            uid TEXT,
            borrowed INTEGER DEFAULT 0,
            publisher TEXT DEFAULT '',
            year TEXT DEFAULT '',
            synopsis TEXT DEFAULT '',
            page1_title TEXT DEFAULT '',
            page1_text TEXT DEFAULT '',
            cover_url TEXT DEFAULT ''
        )
    """)

    # Migrasi aman untuk database lama tanpa menghapus data/UID RFID
    existing_cols = {r["name"] for r in conn.execute("PRAGMA table_info(books)").fetchall()}
    for col, ddl in [
        ("publisher", "TEXT DEFAULT ''"),
        ("year", "TEXT DEFAULT ''"),
        ("synopsis", "TEXT DEFAULT ''"),
        ("page1_title", "TEXT DEFAULT ''"),
        ("page1_text", "TEXT DEFAULT ''"),
        ("cover_url", "TEXT DEFAULT ''"),
    ]:
        if col not in existing_cols:
            conn.execute(f"ALTER TABLE books ADD COLUMN {col} {ddl}")

    if conn.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO books (id, comp, title, author, cat, color, code, uid, borrowed) VALUES (?,?,?,?,?,?,?,?,?)",
            INITIAL_BOOKS,
        )

    # Backfill metadata editorial untuk buku yang kolom sinopsis/halaman 1-nya masih kosong
    rows = conn.execute("SELECT id, title, author, cat, publisher, year, synopsis, page1_title, page1_text FROM books").fetchall()
    for r in rows:
        meta = BOOK_METADATA_DEFAULTS.get(r["title"], {})
        pub = r["publisher"] or meta.get("publisher", "Perpustakaan LIBRA-TWIN")
        yr = r["year"] or meta.get("year", "2024")
        syn = r["synopsis"] or meta.get(
            "synopsis",
            f"Koleksi {r['cat'] or 'Umum'} karya {r['author'] or 'Penulis'} yang tersedia untuk dibaca dan dipinjam di perpustakaan.",
        )
        p1_title = r["page1_title"] or meta.get("page1_title", f"Bab 1: {r['title']}")
        p1_text = r["page1_text"] or meta.get(
            "page1_text",
            f"Selamat membaca “{r['title']}” karya {r['author']}. Tempelkan buku pada titik pindai di rak untuk mencatat peminjaman Anda.",
        )
        if (
            not r["publisher"]
            or not r["year"]
            or not r["synopsis"]
            or not r["page1_title"]
            or not r["page1_text"]
        ):
            conn.execute(
                "UPDATE books SET publisher=?, year=?, synopsis=?, page1_title=?, page1_text=? WHERE id=?",
                (pub, yr, syn, p1_title, p1_text, r["id"]),
            )

    # Konsolidasi prototipe aktif ke RAK A1 & A2 (B1/C1 -> A1, B2/C2 -> A2)
    conn.execute("UPDATE books SET comp = 'A1' WHERE comp IN ('B1', 'C1')")
    conn.execute("UPDATE books SET comp = 'A2' WHERE comp IN ('B2', 'C2')")

    conn.commit()
    conn.close()


init_db()

SESSION_TTL_SEC = 180  # Auto-expire pencarian setelah 3 menit agar antrean tidak macet

# Multi-user state per kompartemen (mis. "A1", "A2")
active_sessions: Dict[str, Dict[str, Any]] = {}
wait_queues: Dict[str, List[Dict[str, Any]]] = {}
recent_verified: Dict[str, Dict[str, Any]] = {}

state = {
    "event_seq": 0,
    "last_log": None,
    "last_unknown_uid": None,
    "last_unknown_reader": None,
}


def parse_led_choice(raw: Optional[str]) -> tuple[str, Optional[list[int]], str]:
    """Konversi 'RAINBOW' atau hex '#RRGGBB' -> (color_label, rgb_or_none, effect)."""
    default_hex, default_rgb = "#F59E0B", [245, 158, 11]
    if not raw:
        return default_hex, default_rgb, "solid"
    cleaned = raw.strip().upper()
    if cleaned == "RAINBOW":
        return "RAINBOW", None, "rainbow"
    s = cleaned.lstrip("#")
    if len(s) == 6:
        try:
            r = int(s[0:2], 16)
            g = int(s[2:4], 16)
            b = int(s[4:6], 16)
            return f"#{s}", [r, g, b], "solid"
        except ValueError:
            pass
    return default_hex, default_rgb, "solid"


def _prune_verified() -> None:
    now = time.time()
    stale = [cid for cid, info in recent_verified.items() if now - info.get("ts", 0) > 6.5]
    for cid in stale:
        recent_verified.pop(cid, None)


def _remove_client_from_queues(client_id: str) -> bool:
    removed = False
    for comp in list(wait_queues.keys()):
        before = len(wait_queues[comp])
        wait_queues[comp] = [q for q in wait_queues[comp] if q["client_id"] != client_id]
        if len(wait_queues[comp]) != before:
            removed = True
        if not wait_queues[comp]:
            wait_queues.pop(comp, None)
    return removed


def _promote_next_in_queue(comp: str) -> Optional[Dict[str, Any]]:
    """Aktifkan antrean berikutnya di kompartemen `comp` (lewati buku yang sudah dipinjam/dihapus)."""
    q = wait_queues.get(comp)
    if not q:
        return None
    conn = get_db()
    promoted = None
    while q:
        candidate = q.pop(0)
        book = conn.execute("SELECT * FROM books WHERE id = ?", (candidate["book_id"],)).fetchone()
        if book and book["borrowed"] == 0 and book["comp"] == comp:
            now = time.time()
            sess = {
                "comp": comp,
                "client_id": candidate["client_id"],
                "book_id": book["id"],
                "title": book["title"],
                "uid": book["uid"] or "",
                "color": candidate["color"],
                "rgb": candidate["rgb"],
                "effect": candidate["effect"],
                "started_at": now,
                "expires_at": now + SESSION_TTL_SEC,
                "msg": "",
                "cls": "",
            }
            active_sessions[comp] = sess
            promoted = sess
            break
    conn.close()
    if not q:
        wait_queues.pop(comp, None)

    if promoted is not None:
        state["event_seq"] += 1
        state["last_log"] = f"giliran antrean: <b>{promoted['title']}</b> → {comp} (LED {promoted['color']})"
        if hw is not None:
            hw.on_search(
                comp,
                uid=promoted["uid"],
                title=promoted["title"],
                rgb=promoted["rgb"],
                effect=promoted["effect"],
            )
    return promoted


def _expire_stale_sessions() -> bool:
    now = time.time()
    changed = False
    for comp in list(active_sessions.keys()):
        sess = active_sessions[comp]
        if now >= sess.get("expires_at", 0):
            active_sessions.pop(comp, None)
            changed = True
            promoted = _promote_next_in_queue(comp)
            if not promoted:
                state["event_seq"] += 1
                state["last_log"] = f"sesi pencarian {comp} otomatis berakhir · lampu padam"
                if hw is not None:
                    hw.on_clear(comp=comp)
    return changed


async def _promote_after_verify_delay(comp: str, delay_sec: float = 2.0) -> None:
    await asyncio.sleep(delay_sec)
    if comp in active_sessions:
        return
    promoted = _promote_next_in_queue(comp)
    if promoted:
        await broadcast()


async def _expiry_watchdog() -> None:
    while True:
        await asyncio.sleep(10)
        if _expire_stale_sessions():
            await broadcast()


class BookPayload(BaseModel):
    title: str
    author: str
    cat: str = "Umum"
    comp: str = "A1"
    color: str = "#973311"
    uid: str = ""
    code: Optional[str] = None
    borrowed: int = 0
    publisher: str = ""
    year: str = ""
    synopsis: str = ""
    page1_title: str = ""
    page1_text: str = ""
    cover_url: str = ""


clients: List[WebSocket] = []
hw: Optional[Any] = None
_event_loop: Optional[asyncio.AbstractEventLoop] = None


def _on_hardware_rfid_tap(uid: str, reader: str) -> None:
    """Dipanggil dari thread MQTT/hardware -> dijadwalkan aman ke event loop FastAPI."""
    if _event_loop is None or _event_loop.is_closed():
        return
    asyncio.run_coroutine_threadsafe(process_rfid_event(uid, reader=reader), _event_loop)


def _on_esp32_node_online(node_id: str) -> None:
    """Saat ESP8266/ESP32 baru konek/reboot, sinkronkan semua kompartemen yang sedang aktif."""
    if hw is None:
        return
    for comp, sess in list(active_sessions.items()):
        try:
            logger.info("[SYNC] Kirim ulang pencarian aktif %s ke node (%s)", comp, node_id)
            hw.on_search(
                comp,
                uid=sess.get("uid", ""),
                title=sess.get("title", ""),
                rgb=sess.get("rgb"),
                effect=sess.get("effect", "solid"),
            )
        except Exception as exc:
            logger.warning("[SYNC] Gagal sinkron ulang %s ke %s: %s", comp, node_id, exc)


DISCOVERY_UDP_PORT = 18830


class _DiscoveryProtocol(asyncio.DatagramProtocol):
    """UDP Auto-Discovery responder: balas broadcast LIBRA_DISCOVER dari ESP8266/ESP32
    agar mikrokontroler otomatis menemukan IP lokal terbaru Raspberry Pi 5."""

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data: bytes, addr):
        try:
            msg = data.decode("utf-8", errors="ignore").strip()
            if "LIBRA_DISCOVER" in msg:
                reply = json.dumps({
                    "service": "libra-mqtt",
                    "port": int(os.getenv("MQTT_PORT", "1883")),
                    "host": socket.gethostname(),
                }).encode("utf-8")
                self.transport.sendto(reply, addr)
                logger.info("[DISCOVERY] Membalas auto-discovery ESP dari %s", addr[0])
        except Exception as exc:
            logger.debug("[DISCOVERY] Error: %s", exc)


def get_server_net_info() -> dict:
    """Ambil WiFi aktif, IP lokal LAN, dan IP Tailscale Raspberry Pi 5 untuk panel Petugas."""
    info = {
        "hostname": socket.gethostname(),
        "wifi": "-",
        "lan_ip": "-",
        "tailscale_ip": "-",
    }
    try:
        out = subprocess.check_output(["hostname", "-I"], text=True, timeout=1.5).strip()
        for ip in out.split():
            if ":" in ip:
                continue
            if ip.startswith("100."):
                if info["tailscale_ip"] == "-":
                    info["tailscale_ip"] = ip
            elif info["lan_ip"] == "-":
                info["lan_ip"] = ip
    except Exception:
        pass
    try:
        out = subprocess.check_output(
            ["nmcli", "-t", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"],
            text=True,
            timeout=1.5,
        )
        for line in out.splitlines():
            parts = line.split(":")
            if len(parts) >= 4 and parts[1] == "wifi" and parts[2] == "connected":
                info["wifi"] = parts[3] or "-"
                break
    except Exception:
        pass
    return info


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global hw, _event_loop
    _event_loop = asyncio.get_running_loop()
    hw_mode = os.getenv("LIBRA_HW_MODE", "mqtt").strip().lower()

    if hw_mode in ("rpi", "mock"):
        hw = _LegacyRpiAdapter(on_rfid_tap=_on_hardware_rfid_tap)
    else:
        hw = MqttHardwareManager(
            on_rfid_tap=_on_hardware_rfid_tap,
            on_node_online=_on_esp32_node_online,
        )

    hw.start()
    discovery_transport = None
    try:
        discovery_transport, _ = await _event_loop.create_datagram_endpoint(
            _DiscoveryProtocol,
            local_addr=("0.0.0.0", DISCOVERY_UDP_PORT),
            allow_broadcast=True,
        )
        logger.info("UDP Auto-Discovery aktif pada port %d", DISCOVERY_UDP_PORT)
    except Exception as exc:
        logger.warning("UDP Auto-Discovery gagal bind port %d: %s", DISCOVERY_UDP_PORT, exc)

    watchdog_task = asyncio.create_task(_expiry_watchdog())
    logger.info("LIBRA-TWIN v3 Multi-User siap (mode=%s) | Status: %s", hw_mode, hw.status())
    try:
        yield
    finally:
        watchdog_task.cancel()
        if discovery_transport is not None:
            discovery_transport.close()
        if hw is not None:
            hw.close()
            hw = None
        _event_loop = None


app = FastAPI(title="LIBRA-TWIN v3 Server (Multi-User + Queue + MQTT)", lifespan=lifespan)


def build_payload() -> dict:
    _prune_verified()
    conn = get_db()
    books = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY id").fetchall()]
    conn.close()

    # Format ringkas active_sessions & queues untuk broadcast multi-user
    sessions_out = {
        comp: {
            "comp": s["comp"],
            "client_id": s["client_id"],
            "book_id": s["book_id"],
            "title": s["title"],
            "color": s["color"],
            "effect": s["effect"],
            "msg": s.get("msg", ""),
            "cls": s.get("cls", ""),
        }
        for comp, s in active_sessions.items()
    }
    queues_out = {
        comp: [
            {
                "position": idx + 1,
                "comp": item["comp"],
                "client_id": item["client_id"],
                "book_id": item["book_id"],
                "title": item["title"],
                "color": item["color"],
                "effect": item["effect"],
            }
            for idx, item in enumerate(items)
        ]
        for comp, items in wait_queues.items()
        if items
    }
    first_sess = next(iter(active_sessions.values()), None)
    return {
        **state,
        "active_book_id": first_sess["book_id"] if first_sess else None,
        "active_sessions": sessions_out,
        "queues": queues_out,
        "recent_verified": dict(recent_verified),
        "books": books,
    }


async def broadcast() -> None:
    payload = build_payload()
    dead = []
    for ws in clients:
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(ws)
    for ws in dead:
        if ws in clients:
            clients.remove(ws)


def reader_to_comp(reader: str) -> Optional[str]:
    """Memetakan nama reader RFID ('RAK A1', 'RAK A2', 'A1', 'A2', 'RAK A', 'RAK B') -> kode kompartemen."""
    r = reader.strip().upper().replace("RAK-", "").replace("RAK ", "").strip()
    if r in ("A1", "A"):
        return "A1"
    if r in ("A2", "B"):
        return "A2"
    if len(r) == 2 and r[0].isalpha() and r[1].isdigit():
        return r
    return None


async def process_rfid_event(
    uid: str,
    reader: str = "RAK A1",
    status: Optional[str] = None,
) -> dict:
    _expire_stale_sessions()
    uid_clean = uid.strip().upper()
    reader_clean = reader.strip().upper()
    scanned_comp = reader_to_comp(reader_clean)
    status_clean = status.strip().upper() if status else None

    conn = get_db()
    scanned = conn.execute("SELECT * FROM books WHERE UPPER(uid) = ?", (uid_clean,)).fetchone()

    if not scanned:
        conn.close()
        state["event_seq"] += 1
        state["last_unknown_uid"] = uid_clean
        state["last_unknown_reader"] = reader_clean
        state["last_log"] = f"[{reader_clean}] tag RFID tak dikenal ({uid_clean})"
        restore_sess = active_sessions.get(scanned_comp) if scanned_comp else None
        if hw is not None:
            hw.on_unknown_tag(
                reader_clean,
                restore_comp=restore_sess["comp"] if restore_sess else None,
                rgb=restore_sess.get("rgb") if restore_sess else None,
                effect=restore_sess.get("effect", "solid") if restore_sess else "solid",
            )
        await broadcast()
        return {"ok": False, "reason": "unknown_uid", "uid": uid_clean}

    if status_clean == "TERSEDIA":
        old_comp = scanned["comp"]
        new_comp = scanned_comp or old_comp
        conn.execute("UPDATE books SET borrowed = 0, comp = ? WHERE id = ?", (new_comp, scanned["id"]))
        conn.commit()
        conn.close()
        state["event_seq"] += 1
        if new_comp != old_comp:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · lokasi berpindah {old_comp} → <b>{new_comp}</b>"
        else:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · tersedia di rak {new_comp}"
        if hw is not None and new_comp not in active_sessions:
            hw.on_returned(new_comp)
        await broadcast()
        return {"ok": True, "action": "returned", "comp": new_comp, "moved_from": old_comp if new_comp != old_comp else None}

    # --- Kasus 1: Cocok dengan salah satu sesi pencarian aktif (multi-rak) ---
    matched_comp = None
    matched_sess = None
    for comp, sess in active_sessions.items():
        if sess["book_id"] == scanned["id"]:
            matched_comp = comp
            matched_sess = sess
            break

    if matched_sess is not None and matched_comp is not None:
        conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (scanned["id"],))
        conn.commit()
        conn.close()
        active_sessions.pop(matched_comp, None)
        recent_verified[matched_sess["client_id"]] = {
            "book_id": scanned["id"],
            "title": scanned["title"],
            "comp": matched_comp,
            "msg": f"Selamat membaca! “{scanned['title']}” berhasil dicatat dan lampu padam.",
            "ts": time.time(),
        }
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> terverifikasi RFID ✓ ({matched_comp})"
        if hw is not None:
            hw.on_verified(matched_comp)
        if wait_queues.get(matched_comp):
            asyncio.create_task(_promote_after_verify_delay(matched_comp, 2.0))
        await broadcast()
        return {"ok": True, "action": "verified", "comp": matched_comp}

    # --- Kasus 2: Buku salah di-tap pada kompartemen yang sedang ada pencarian aktif ---
    target_sess = active_sessions.get(scanned_comp) if scanned_comp else None
    if target_sess is not None:
        conn.close()
        target_sess["msg"] = f"Ini bukan buku yang dicari. Terpindai: “{scanned['title']}”"
        target_sess["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] buku salah terpindai (<b>{scanned['title']}</b>) · lampu {target_sess['comp']} tetap menyala"
        if hw is not None:
            hw.on_wrong_book(
                target_sess["comp"],
                rgb=target_sess.get("rgb"),
                effect=target_sess.get("effect", "solid"),
            )
        await broadcast()
        return {"ok": False, "action": "wrong_book", "scanned_title": scanned["title"], "comp": target_sess["comp"]}

    # --- Kasus 3: Idle di kompartemen tersebut -> Toggle Pinjam / Kembali + Dynamic Relocation ---
    if scanned["borrowed"] == 1:
        old_comp = scanned["comp"]
        new_comp = scanned_comp or old_comp
        conn.execute("UPDATE books SET borrowed = 0, comp = ? WHERE id = ?", (new_comp, scanned["id"]))
        conn.commit()
        conn.close()
        state["event_seq"] += 1
        if new_comp != old_comp:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · lokasi berpindah {old_comp} → <b>{new_comp}</b>"
        else:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · tersedia di rak {new_comp}"
        if hw is not None and new_comp not in active_sessions:
            hw.on_returned(new_comp)
        await broadcast()
        return {"ok": True, "action": "returned", "comp": new_comp, "moved_from": old_comp if new_comp != old_comp else None}

    conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (scanned["id"],))
    conn.commit()
    conn.close()
    state["event_seq"] += 1
    state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dipinjam langsung · tidak ada di rak"
    if hw is not None:
        hw.on_direct_borrow(scanned_comp or scanned["comp"])
    await broadcast()
    return {"ok": True, "action": "borrowed"}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"), headers={"Cache-Control": "no-store"})


@app.get("/api/state")
def api_state():
    return build_payload()


@app.post("/api/books")
async def api_create_book(payload: BookPayload):
    title = payload.title.strip()
    author = payload.author.strip()
    cat = payload.cat.strip() or "Umum"
    comp = payload.comp.strip().upper() or "A1"
    color = payload.color.strip() or "#973311"
    uid = payload.uid.strip().upper()
    borrowed = 1 if payload.borrowed else 0
    publisher = payload.publisher.strip() or "Perpustakaan LIBRA-TWIN"
    year = payload.year.strip() or "2024"
    synopsis = payload.synopsis.strip() or f"Koleksi {cat} karya {author} yang tersedia di Rak {comp}."
    page1_title = payload.page1_title.strip() or f"Bab 1: {title}"
    page1_text = payload.page1_text.strip() or f"Cuplikan halaman pertama dari buku “{title}” karya {author}."
    cover_url = payload.cover_url.strip()

    if not title or not author:
        return {"ok": False, "error": "Judul dan pengarang wajib diisi."}

    conn = get_db()
    if uid:
        dup = conn.execute("SELECT id, title FROM books WHERE UPPER(uid) = ?", (uid,)).fetchone()
        if dup:
            conn.close()
            return {"ok": False, "error": f"UID {uid} sudah dipakai buku “{dup['title']}”."}

    row = conn.execute("SELECT COALESCE(MAX(id), -1) + 1 AS next_id FROM books").fetchone()
    next_id = int(row["next_id"])
    code = (payload.code or "").strip() or f"BK-{1000 + next_id * 37}"

    conn.execute(
        """INSERT INTO books
           (id, comp, title, author, cat, color, code, uid, borrowed, publisher, year, synopsis, page1_title, page1_text, cover_url)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (next_id, comp, title, author, cat, color, code, uid, borrowed, publisher, year, synopsis, page1_title, page1_text, cover_url),
    )
    conn.commit()
    created = dict(conn.execute("SELECT * FROM books WHERE id = ?", (next_id,)).fetchone())
    conn.close()

    if uid and state.get("last_unknown_uid") == uid:
        state["last_unknown_uid"] = None
        state["last_unknown_reader"] = None
    state["event_seq"] += 1
    state["last_log"] = f"petugas menambahkan buku <b>{title}</b> ({comp})"
    await broadcast()
    return {"ok": True, "book": created}


@app.put("/api/books/{book_id}")
async def api_update_book(book_id: int, payload: BookPayload):
    title = payload.title.strip()
    author = payload.author.strip()
    cat = payload.cat.strip() or "Umum"
    comp = payload.comp.strip().upper() or "A1"
    color = payload.color.strip() or "#973311"
    uid = payload.uid.strip().upper()
    borrowed = 1 if payload.borrowed else 0

    if not title or not author:
        return {"ok": False, "error": "Judul dan pengarang wajib diisi."}

    conn = get_db()
    existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if not existing:
        conn.close()
        return {"ok": False, "error": "Buku tidak ditemukan."}

    if uid:
        dup = conn.execute(
            "SELECT id, title FROM books WHERE UPPER(uid) = ? AND id != ?",
            (uid, book_id),
        ).fetchone()
        if dup:
            conn.close()
            return {"ok": False, "error": f"UID {uid} sudah dipakai buku “{dup['title']}”."}

    code = (payload.code or "").strip() or existing["code"]
    publisher = payload.publisher.strip() or existing["publisher"] or "Perpustakaan LIBRA-TWIN"
    year = payload.year.strip() or existing["year"] or "2024"
    synopsis = payload.synopsis.strip() or existing["synopsis"] or ""
    page1_title = payload.page1_title.strip() or existing["page1_title"] or f"Bab 1: {title}"
    page1_text = payload.page1_text.strip() or existing["page1_text"] or ""
    cover_url = payload.cover_url.strip()

    conn.execute(
        """UPDATE books
           SET comp=?, title=?, author=?, cat=?, color=?, code=?, uid=?, borrowed=?,
               publisher=?, year=?, synopsis=?, page1_title=?, page1_text=?, cover_url=?
           WHERE id=?""",
        (comp, title, author, cat, color, code, uid, borrowed, publisher, year, synopsis, page1_title, page1_text, cover_url, book_id),
    )
    conn.commit()
    updated = dict(conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone())
    conn.close()

    if uid and state.get("last_unknown_uid") == uid:
        state["last_unknown_uid"] = None
        state["last_unknown_reader"] = None
    state["event_seq"] += 1
    state["last_log"] = f"petugas memperbarui buku <b>{title}</b> ({comp})"
    await broadcast()
    return {"ok": True, "book": updated}


@app.delete("/api/books/{book_id}")
async def api_delete_book(book_id: int):
    conn = get_db()
    existing = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    if not existing:
        conn.close()
        return {"ok": False, "error": "Buku tidak ditemukan."}

    conn.execute("DELETE FROM books WHERE id = ?", (book_id,))
    conn.commit()
    conn.close()

    for comp in list(active_sessions.keys()):
        if active_sessions[comp]["book_id"] == book_id:
            active_sessions.pop(comp, None)
            if not _promote_next_in_queue(comp) and hw is not None:
                hw.on_clear(comp=comp)
    for comp in list(wait_queues.keys()):
        wait_queues[comp] = [q for q in wait_queues[comp] if q["book_id"] != book_id]
        if not wait_queues[comp]:
            wait_queues.pop(comp, None)

    state["event_seq"] += 1
    state["last_log"] = f"petugas menghapus buku <b>{existing['title']}</b>"
    await broadcast()
    return {"ok": True, "deleted_id": book_id}


@app.get("/api/hardware")
def api_hardware():
    if hw is None:
        return {"ok": False, "error": "Hardware manager belum aktif"}
    return {"ok": True, "server": get_server_net_info(), **hw.status()}


@app.post("/api/hardware/test/{action}")
def api_hardware_test(action: str, node: Optional[str] = None):
    if hw is None:
        return {"ok": False, "error": "Hardware manager belum aktif"}
    allowed = {"test_led", "test_buzzer", "clear"}
    if action not in allowed:
        return {"ok": False, "error": f"action harus salah satu dari: {sorted(allowed)}"}
    ok = hw.send_test(action=action, target_node=node)
    return {"ok": ok, "action": action, "node": node}


@app.post("/api/locate/{book_id}")
async def api_locate(
    book_id: int,
    color: Optional[str] = None,
    client_id: str = "default",
):
    _expire_stale_sessions()
    cid = (client_id or "default").strip()[:64]
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    conn.close()
    if not book:
        return {"ok": False, "error": "Buku tidak ditemukan."}
    if book["borrowed"] == 1:
        return {"ok": False, "reason": "borrowed", "error": f"Buku “{book['title']}” sedang dipinjam."}

    comp = book["comp"]
    col_label, rgb_col, effect = parse_led_choice(color)

    # Hapus antrean lama milik client ini (1 perangkat = 1 pencarian aktif/antrean)
    _remove_client_from_queues(cid)
    recent_verified.pop(cid, None)

    # Jika client ini sedang memegang kompartemen LAIN, lepaskan kompartemen lama itu dulu
    for old_comp in list(active_sessions.keys()):
        if old_comp != comp and active_sessions[old_comp]["client_id"] == cid:
            active_sessions.pop(old_comp, None)
            if not _promote_next_in_queue(old_comp) and hw is not None:
                hw.on_clear(comp=old_comp)

    current = active_sessions.get(comp)

    # Kasus A: Kompartemen sedang dipakai PENGUNJUNG LAIN -> masuk antrean FIFO!
    if current is not None and current["client_id"] != cid:
        q = wait_queues.setdefault(comp, [])
        q.append({
            "comp": comp,
            "client_id": cid,
            "book_id": book_id,
            "title": book["title"],
            "uid": book["uid"] or "",
            "color": col_label,
            "rgb": rgb_col,
            "effect": effect,
            "queued_at": time.time(),
        })
        pos = len(q)
        state["event_seq"] += 1
        state["last_log"] = f"antrean #{pos} di {comp}: <b>{book['title']}</b> (menunggu lampu {current['color']})"
        await broadcast()
        return {
            "ok": True,
            "status": "queued",
            "position": pos,
            "comp": comp,
            "current_color": current["color"],
            "current_effect": current["effect"],
            "current_title": current["title"],
            "my_color": col_label,
        }

    # Kasus B: Kompartemen bebas atau milik client ini sendiri -> langsung nyalakan!
    now = time.time()
    active_sessions[comp] = {
        "comp": comp,
        "client_id": cid,
        "book_id": book_id,
        "title": book["title"],
        "uid": book["uid"] or "",
        "color": col_label,
        "rgb": rgb_col,
        "effect": effect,
        "started_at": now,
        "expires_at": now + SESSION_TTL_SEC,
        "msg": "",
        "cls": "",
    }
    state["event_seq"] += 1
    state["last_log"] = f"cari <b>{book['title']}</b> → {comp} (LED {col_label})"
    if hw is not None:
        hw.on_search(comp, uid=book["uid"] or "", title=book["title"] or "", rgb=rgb_col, effect=effect)
    await broadcast()
    return {"ok": True, "status": "active", "comp": comp, "color": col_label, "rgb": rgb_col, "effect": effect}


@app.post("/api/cancel")
async def api_cancel(client_id: Optional[str] = None, all_sessions: int = 0):
    _expire_stale_sessions()
    if all_sessions == 1 or not client_id:
        active_sessions.clear()
        wait_queues.clear()
        recent_verified.clear()
        state["event_seq"] += 1
        state["last_log"] = "semua pencarian dibatalkan · lampu padam"
        if hw is not None:
            hw.on_clear()
        await broadcast()
        return {"ok": True}

    cid = client_id.strip()[:64]
    recent_verified.pop(cid, None)
    was_queued = _remove_client_from_queues(cid)
    released_comp = None
    for comp in list(active_sessions.keys()):
        if active_sessions[comp]["client_id"] == cid:
            active_sessions.pop(comp, None)
            released_comp = comp
            promoted = _promote_next_in_queue(comp)
            if not promoted and hw is not None:
                hw.on_clear(comp=comp)

    if released_comp or was_queued:
        state["event_seq"] += 1
        if released_comp:
            state["last_log"] = f"pencarian {released_comp} dibatalkan"
        else:
            state["last_log"] = "antrean pencarian dibatalkan"
        await broadcast()
    return {"ok": True, "released_comp": released_comp, "was_queued": was_queued}


@app.post("/api/simulate-take/{is_correct}")
async def api_simulate_take(is_correct: int, client_id: Optional[str] = None):
    _expire_stale_sessions()
    sess = None
    comp = None
    if client_id:
        for c, s in active_sessions.items():
            if s["client_id"] == client_id:
                comp, sess = c, s
                break
    if sess is None and active_sessions:
        comp, sess = next(iter(active_sessions.items()))
    if sess is None or comp is None:
        return {"ok": False}

    bid = sess["book_id"]
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
    if is_correct == 1 and book:
        conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (bid,))
        conn.commit()
        active_sessions.pop(comp, None)
        recent_verified[sess["client_id"]] = {
            "book_id": bid,
            "title": book["title"],
            "comp": comp,
            "msg": f"Selamat membaca! “{book['title']}” berhasil dicatat dan lampu padam.",
            "ts": time.time(),
        }
        state["event_seq"] += 1
        state["last_log"] = f"<b>{book['title']}</b> diambil · database diperbarui ({comp})"
        if hw is not None:
            hw.on_verified(comp)
        if wait_queues.get(comp):
            asyncio.create_task(_promote_after_verify_delay(comp, 2.0))
    elif book:
        other = conn.execute("SELECT title FROM books WHERE id != ? LIMIT 1", (bid,)).fetchone()
        other_title = other["title"] if other else "Buku Lain"
        sess["msg"] = f"Ini bukan buku yang dicari. Terpindai: “{other_title}”"
        sess["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"buku salah (<b>{other_title}</b>) · lampu {comp} tetap menyala"
        if hw is not None:
            hw.on_wrong_book(comp, rgb=sess.get("rgb"), effect=sess.get("effect", "solid"))
    conn.close()
    await broadcast()
    return {"ok": True}


@app.post("/api/rfid-event/{uid}")
async def api_rfid_event(
    uid: str,
    reader: str = "RAK A1",
    status: Optional[str] = None,
):
    return await process_rfid_event(uid=uid, reader=reader, status=status)


class AiChatPayload(BaseModel):
    message: str
    client_id: str = "default"
    default_color: Optional[str] = "#F59E0B"


class VisionPayload(BaseModel):
    image_data: str = ""
    ocr_text: str = ""


@app.post("/api/ai/chat")
async def api_ai_chat(payload: AiChatPayload):
    _expire_stale_sessions()
    msg = (payload.message or "").strip()
    if not msg:
        return {"ok": False, "error": "Pesan tidak boleh kosong."}

    conn = get_db()
    books = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY id").fetchall()]
    conn.close()

    res = ai_engine.build_ai_chat_response(msg, books, active_sessions, client_id=payload.client_id)
    action = res["intent"].get("action")
    chosen_color = res["intent"].get("color") or payload.default_color or "#F59E0B"
    locate_result = None

    if action == "cancel":
        locate_result = await api_cancel(client_id=payload.client_id)
    elif action == "locate" and res.get("target_book"):
        tb = res["target_book"]
        locate_result = await api_locate(tb["id"], color=chosen_color, client_id=payload.client_id)
        if locate_result and locate_result.get("status") == "queued":
            res["reply"] = (
                f"Saya menemukan “{tb['title']}” di RAK-{tb['comp']} (kecocokan {tb.get('ai_score', 90)}%). "
                f"Anda masuk antrean #{locate_result['position']} karena RAK-{tb['comp']} sedang dipakai pengunjung lain. "
                f"Lampu akan otomatis menyala sesuai pilihan Anda saat giliran tiba!"
            )

    return {
        "ok": True,
        "reply": res["reply"],
        "intent": res["intent"],
        "chosen_color": chosen_color,
        "matches": res["matches"],
        "locate_result": locate_result,
        "latency_ms": res["latency_ms"],
        "engine": res["engine"],
    }


@app.get("/api/ai/recommend/{book_id}")
def api_ai_recommend(book_id: int):
    conn = get_db()
    books = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY id").fetchall()]
    conn.close()
    recs = ai_engine.recommend_similar_books(book_id, books, top_k=3)
    return {
        "ok": True,
        "book_id": book_id,
        "recommendations": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "comp": b["comp"],
                "cat": b.get("cat", ""),
                "borrowed": b.get("borrowed", 0),
                "color": b.get("color", "#973311"),
                "ai_score": b["ai_score"],
            }
            for b in recs
        ],
    }


@app.post("/api/ai/vision-catalog")
def api_ai_vision_catalog(payload: VisionPayload):
    covers_dir = os.path.join(STATIC_DIR, "covers")
    result = ai_engine.analyze_cover_image(payload.image_data, payload.ocr_text, save_dir=covers_dir)
    return {"ok": True, **result}


@app.post("/api/ai/vision-find")
def api_ai_vision_find(payload: VisionPayload):
    conn = get_db()
    books = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY id").fetchall()]
    conn.close()
    result = ai_engine.vision_find_books(payload.image_data, payload.ocr_text, books, top_k=3)
    return {"ok": True, **result}


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    clients.append(ws)
    await ws.send_json(build_payload())
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        if ws in clients:
            clients.remove(ws)


if os.path.isdir(STATIC_DIR):
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
