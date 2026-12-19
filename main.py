import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from mqtt_hardware import MqttHardwareManager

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

    def on_clear(self) -> None:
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

state = {
    "active_book_id": None,
    "sess": "idle",
    "msg": "",
    "cls": "",
    "event_seq": 0,
    "last_log": None,
    "last_unknown_uid": None,
    "last_unknown_reader": None,
    "led_color": "#F59E0B",
    "led_rgb": [245, 158, 11],
    "led_effect": "solid",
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
    """Saat ESP32 baru konek/reboot, sinkronkan LED jika ada pencarian aktif."""
    if hw is None:
        return
    active_id = state.get("active_book_id")
    if active_id is None:
        return
    try:
        conn = get_db()
        book = conn.execute("SELECT comp, uid, title FROM books WHERE id = ?", (active_id,)).fetchone()
        conn.close()
        if book:
            logger.info("[SYNC] Kirim ulang status pencarian %s ke node baru online (%s)", book["comp"], node_id)
            hw.on_search(
                book["comp"],
                uid=book["uid"] or "",
                title=book["title"] or "",
                rgb=state.get("led_rgb"),
                effect=state.get("led_effect", "solid"),
            )
    except Exception as exc:
        logger.warning("[SYNC] Gagal sinkron ulang ke %s: %s", node_id, exc)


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
    logger.info("LIBRA-TWIN v3 siap (mode=%s) | Status: %s", hw_mode, hw.status())
    try:
        yield
    finally:
        if hw is not None:
            hw.close()
            hw = None
        _event_loop = None


app = FastAPI(title="LIBRA-TWIN v3 Server (Raspberry Pi + MQTT + ESP32)", lifespan=lifespan)


def build_payload() -> dict:
    conn = get_db()
    books = [dict(r) for r in conn.execute("SELECT * FROM books ORDER BY id").fetchall()]
    conn.close()
    return {**state, "books": books}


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
    uid_clean = uid.strip().upper()
    reader_clean = reader.strip().upper()
    scanned_comp = reader_to_comp(reader_clean)
    status_clean = status.strip().upper() if status else None

    conn = get_db()
    scanned = conn.execute("SELECT * FROM books WHERE UPPER(uid) = ?", (uid_clean,)).fetchone()
    active_id = state["active_book_id"]
    active_book = (
        conn.execute("SELECT * FROM books WHERE id = ?", (active_id,)).fetchone()
        if active_id is not None
        else None
    )

    if not scanned:
        conn.close()
        state["event_seq"] += 1
        state["last_unknown_uid"] = uid_clean
        state["last_unknown_reader"] = reader_clean
        state["last_log"] = f"[{reader_clean}] tag RFID tak dikenal ({uid_clean})"
        if hw is not None:
            hw.on_unknown_tag(
                reader_clean,
                restore_comp=active_book["comp"] if active_book else None,
                rgb=state.get("led_rgb"),
                effect=state.get("led_effect", "solid"),
            )
        await broadcast()
        return {"ok": False, "reason": "unknown_uid", "uid": uid_clean}

    if status_clean == "TERSEDIA":
        old_comp = scanned["comp"]
        new_comp = scanned_comp or old_comp
        conn.execute("UPDATE books SET borrowed = 0, comp = ? WHERE id = ?", (new_comp, scanned["id"]))
        conn.commit()
        conn.close()
        if state["active_book_id"] is None and state["sess"] == "verified":
            state["sess"] = "idle"
            state["msg"] = ""
            state["cls"] = ""
        state["event_seq"] += 1
        if new_comp != old_comp:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · lokasi berpindah {old_comp} → <b>{new_comp}</b>"
        else:
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · tersedia di rak {new_comp}"
        if hw is not None and state["active_book_id"] is None:
            hw.on_returned(new_comp)
        await broadcast()
        return {"ok": True, "action": "returned", "comp": new_comp, "moved_from": old_comp if new_comp != old_comp else None}

    # --- Kasus 1: Sedang ada pencarian aktif ---
    if active_book is not None:
        if scanned["id"] == active_book["id"]:
            conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (scanned["id"],))
            conn.commit()
            conn.close()
            state["sess"] = "verified"
            state["msg"] = "Buku terambil ✓ Terverifikasi RFID, lampu padam"
            state["cls"] = "ok"
            state["active_book_id"] = None
            state["event_seq"] += 1
            state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> terverifikasi RFID ✓"
            if hw is not None:
                hw.on_verified(scanned["comp"])
            await broadcast()
            return {"ok": True, "action": "verified"}

        conn.close()
        state["msg"] = f"Ini bukan buku yang dicari. Terpindai: “{scanned['title']}”"
        state["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] buku salah terpindai (<b>{scanned['title']}</b>) · lampu tetap menyala"
        if hw is not None:
            hw.on_wrong_book(active_book["comp"], rgb=state.get("led_rgb"), effect=state.get("led_effect", "solid"))
        await broadcast()
        return {"ok": False, "action": "wrong_book", "scanned_title": scanned["title"]}

    # --- Kasus 2: Idle -> Mode Tap Toggle + Dynamic Relocation ---
    if state["sess"] == "verified":
        state["sess"] = "idle"
        state["msg"] = ""
        state["cls"] = ""

    if scanned["borrowed"] == 1:
        # Buku dikembalikan -> lokasi otomatis mengikuti rak tempat buku di-scan!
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
        if hw is not None:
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

    if state["active_book_id"] == book_id:
        state["active_book_id"] = None
        state["sess"] = "idle"
        state["msg"] = ""
        state["cls"] = ""
        if hw is not None:
            hw.on_clear()

    state["event_seq"] += 1
    state["last_log"] = f"petugas menghapus buku <b>{existing['title']}</b>"
    await broadcast()
    return {"ok": True, "deleted_id": book_id}


@app.get("/api/hardware")
def api_hardware():
    if hw is None:
        return {"ok": False, "error": "Hardware manager belum aktif"}
    return {"ok": True, **hw.status()}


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
async def api_locate(book_id: int, color: Optional[str] = None):
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
    conn.close()
    if not book:
        return {"ok": False}
    if book["borrowed"] == 1:
        state["active_book_id"] = None
        state["sess"] = "idle"
        state["msg"] = f"Buku “{book['title']}” sedang tidak ada di rak (dipinjam)."
        state["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"gagal cari <b>{book['title']}</b> · tidak ada di rak"
        if hw is not None:
            hw.on_clear()
        await broadcast()
        return {"ok": False, "reason": "borrowed"}

    col_label, rgb_col, effect = parse_led_choice(color or state.get("led_color"))
    state["led_color"] = col_label
    state["led_rgb"] = rgb_col
    state["led_effect"] = effect
    state["active_book_id"] = book_id
    state["sess"] = "led"
    state["msg"] = ""
    state["cls"] = ""
    state["event_seq"] += 1
    state["last_log"] = f"cari <b>{book['title']}</b> → {book['comp']} (LED {col_label})"
    if hw is not None:
        hw.on_search(book["comp"], uid=book["uid"] or "", title=book["title"] or "", rgb=rgb_col, effect=effect)
    await broadcast()
    return {"ok": True, "color": col_label, "rgb": rgb_col, "effect": effect}


@app.post("/api/cancel")
async def api_cancel():
    state["active_book_id"] = None
    state["sess"] = "idle"
    state["msg"] = ""
    state["cls"] = ""
    state["event_seq"] += 1
    state["last_log"] = "pencarian dibatalkan · lampu padam"
    if hw is not None:
        hw.on_clear()
    await broadcast()
    return {"ok": True}


@app.post("/api/simulate-take/{is_correct}")
async def api_simulate_take(is_correct: int):
    bid = state["active_book_id"]
    if bid is None:
        return {"ok": False}
    conn = get_db()
    book = conn.execute("SELECT * FROM books WHERE id = ?", (bid,)).fetchone()
    if is_correct == 1 and book:
        conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (bid,))
        conn.commit()
        state["sess"] = "verified"
        state["msg"] = "Buku terambil ✓ Lokasi diperbarui, lampu padam"
        state["cls"] = "ok"
        state["active_book_id"] = None
        state["event_seq"] += 1
        state["last_log"] = f"<b>{book['title']}</b> diambil · database diperbarui"
        if hw is not None:
            hw.on_verified(book["comp"])
    elif book:
        other = conn.execute("SELECT * FROM books WHERE id = ?", ((bid + 5) % 20,)).fetchone()
        state["msg"] = f"Ini bukan buku yang dicari. Terpindai: “{other['title']}”"
        state["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"buku salah (<b>{other['title']}</b>) · lampu tetap menyala"
        if hw is not None:
            hw.on_wrong_book(book["comp"], rgb=state.get("led_rgb"), effect=state.get("led_effect", "solid"))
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
