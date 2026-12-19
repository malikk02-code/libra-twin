import asyncio
import logging
import os
import sqlite3
from contextlib import asynccontextmanager
from typing import Any, List, Optional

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
    (0, "A1", "Laskar Pelangi", "Andrea Hirata", "Novel", "#c0643a", "BK-1000", "E6348005", 0),
    (1, "A1", "Bumi Manusia", "Pramoedya A. Toer", "Novel", "#7a3b2e", "BK-1037", "04A1B201", 0),
    (2, "A1", "Filosofi Teras", "Henry Manampiring", "Filsafat", "#2f6f6a", "BK-1074", "04A1B202", 0),
    (3, "A1", "Atomic Habits", "James Clear", "Pengembangan Diri", "#d9a441", "BK-1111", "04A1B203", 0),
    (4, "A2", "Algoritma dan Pemrograman", "Rinaldi Munir", "Teknologi", "#35507a", "BK-1148", "04A1B204", 0),
    (5, "A2", "Sistem Digital", "Morris Mano", "Teknik", "#4c6b4a", "BK-1185", "04A1B205", 0),
    (6, "A2", "Mikroprosesor", "Barry Brey", "Teknik", "#8a4f7d", "BK-1222", "04A1B206", 0),
    (7, "B1", "Sapiens", "Yuval Noah Harari", "Sejarah", "#b5834a", "BK-1259", "04A1B207", 0),
    (8, "B1", "Cantik Itu Luka", "Eka Kurniawan", "Novel", "#933b3b", "BK-1296", "04A1B208", 0),
    (9, "B1", "Negeri 5 Menara", "Ahmad Fuadi", "Novel", "#3d7ea6", "BK-1333", "04A1B209", 0),
    (10, "B2", "Clean Code", "Robert C. Martin", "Teknologi", "#2e4057", "BK-1370", "C7BD7F05", 0),
    (11, "B2", "Embedded Systems", "Jonathan Valvano", "Teknik", "#6b8f3a", "BK-1407", "04A1B20B", 0),
    (12, "B2", "Internet of Things", "Rajkumar Buyya", "Teknologi", "#a0522d", "BK-1444", "04A1B20C", 0),
    (13, "B2", "Basis Data", "Fathansyah", "Teknologi", "#5b4b8a", "BK-1481", "04A1B20D", 0),
    (14, "C1", "Pengantar Ekonomi", "N. Gregory Mankiw", "Ekonomi", "#9c6b30", "BK-1518", "04A1B20E", 0),
    (15, "C1", "Psikologi Sosial", "Shelley Taylor", "Psikologi", "#7d3c63", "BK-1555", "04A1B20F", 0),
    (16, "C1", "Pancasila", "Kaelan", "Sosial", "#3b6b5a", "BK-1592", "04A1B210", 0),
    (17, "C2", "Fisika Dasar", "David Halliday", "Sains", "#2d5f8b", "BK-1629", "04A1B211", 0),
    (18, "C2", "Kalkulus", "James Stewart", "Matematika", "#8b3a2d", "BK-1666", "04A1B212", 0),
    (19, "C2", "Kimia Dasar", "Raymond Chang", "Sains", "#5f7f30", "BK-1703", "04A1B213", 0),
]


class _LegacyRpiAdapter:
    """Adapter opsional jika pengguna ingin kembali ke mode direct wiring Pi 5 (LIBRA_HW_MODE=rpi/mock)."""

    def __init__(self, on_rfid_tap):
        from hardware import HardwareManager

        self._hw = HardwareManager(on_rfid_tap=on_rfid_tap)

    def start(self) -> None:
        self._hw.start()

    def on_search(self, comp: str, uid: str = "", title: str = "") -> None:
        self._hw.led.show_searching(comp)
        self._hw.buzzer.beep_locate()

    def on_verified(self, comp: str, hold_ms: int = 1800) -> None:
        self._hw.led.show_verified(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_verified()

    def on_wrong_book(self, target_comp: str) -> None:
        self._hw.led.show_wrong_book(target_comp)
        self._hw.buzzer.beep_wrong_book()

    def on_returned(self, comp: str, hold_ms: int = 1500) -> None:
        self._hw.led.show_returned(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_ok()

    def on_direct_borrow(self, comp: str, hold_ms: int = 1500) -> None:
        self._hw.led.show_direct_borrow(comp, hold_sec=hold_ms / 1000.0)
        self._hw.buzzer.beep_ok()

    def on_unknown_tag(self, reader: str, restore_comp: Optional[str] = None) -> None:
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
            borrowed INTEGER DEFAULT 0
        )
    """)
    if conn.execute("SELECT COUNT(*) FROM books").fetchone()[0] == 0:
        conn.executemany(
            "INSERT INTO books (id, comp, title, author, cat, color, code, uid, borrowed) VALUES (?,?,?,?,?,?,?,?,?)",
            INITIAL_BOOKS,
        )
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
}


class BookPayload(BaseModel):
    title: str
    author: str
    cat: str = "Umum"
    comp: str = "A1"
    color: str = "#b54722"
    uid: str = ""
    code: Optional[str] = None
    borrowed: int = 0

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
            hw.on_search(book["comp"], uid=book["uid"] or "", title=book["title"] or "")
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


async def process_rfid_event(
    uid: str,
    reader: str = "RAK A",
    status: Optional[str] = None,
) -> dict:
    """
    Memproses event RFID (Mode Tap):
      - Saat ada pencarian aktif:
          * Tag == buku dicari -> verifikasi OK (borrowed=1, LED hijau lalu padam).
          * Tag != buku dicari -> peringatan buku salah (status buku salah TIDAK diubah,
            LED kedip merah lalu tetap kuning di rak target).
      - Saat idle (toggle pinjam/kembali):
          * Buku dipinjam (borrowed=1) -> dikembalikan (borrowed=0, LED hijau).
          * Buku tersedia (borrowed=0) -> pinjam langsung (borrowed=1, LED biru/cyan).
      - Tag tak dikenal -> catat UID ke log UI + LED kedip merah singkat.
    """
    uid_clean = uid.strip().upper()
    reader_clean = reader.strip().upper()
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
            )
        await broadcast()
        return {"ok": False, "reason": "unknown_uid", "uid": uid_clean}

    # Dukungan opsional jika pemanggil API secara eksplisit mengirim status=TERSEDIA
    if status_clean == "TERSEDIA":
        conn.execute("UPDATE books SET borrowed = 0 WHERE id = ?", (scanned["id"],))
        conn.commit()
        conn.close()
        if state["active_book_id"] is None and state["sess"] == "verified":
            state["sess"] = "idle"
            state["msg"] = ""
            state["cls"] = ""
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · tersedia di rak {scanned['comp']}"
        if hw is not None and state["active_book_id"] is None:
            hw.on_returned(scanned["comp"])
        await broadcast()
        return {"ok": True, "action": "returned"}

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

        # Buku salah di-tap saat mencari -> JANGAN ubah status borrowed buku yang salah
        conn.close()
        state["msg"] = f"Ini bukan buku yang dicari. Terpindai: “{scanned['title']}”"
        state["cls"] = "err"
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] buku salah terpindai (<b>{scanned['title']}</b>) · lampu tetap menyala"
        if hw is not None:
            hw.on_wrong_book(active_book["comp"])
        await broadcast()
        return {"ok": False, "action": "wrong_book", "scanned_title": scanned["title"]}

    # --- Kasus 2: Idle -> Mode Tap Toggle (Pinjam Langsung / Pengembalian) ---
    if state["sess"] == "verified":
        state["sess"] = "idle"
        state["msg"] = ""
        state["cls"] = ""

    if scanned["borrowed"] == 1:
        conn.execute("UPDATE books SET borrowed = 0 WHERE id = ?", (scanned["id"],))
        conn.commit()
        conn.close()
        state["event_seq"] += 1
        state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dikembalikan · tersedia di rak {scanned['comp']}"
        if hw is not None:
            hw.on_returned(scanned["comp"])
        await broadcast()
        return {"ok": True, "action": "returned"}

    conn.execute("UPDATE books SET borrowed = 1 WHERE id = ?", (scanned["id"],))
    conn.commit()
    conn.close()
    state["event_seq"] += 1
    state["last_log"] = f"[{reader_clean}] <b>{scanned['title']}</b> dipinjam langsung · tidak ada di rak"
    if hw is not None:
        hw.on_direct_borrow(scanned["comp"])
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
    color = payload.color.strip() or "#b54722"
    uid = payload.uid.strip().upper()
    borrowed = 1 if payload.borrowed else 0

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
        "INSERT INTO books (id, comp, title, author, cat, color, code, uid, borrowed) VALUES (?,?,?,?,?,?,?,?,?)",
        (next_id, comp, title, author, cat, color, code, uid, borrowed),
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
    color = payload.color.strip() or "#b54722"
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
    conn.execute(
        "UPDATE books SET comp=?, title=?, author=?, cat=?, color=?, code=?, uid=?, borrowed=? WHERE id=?",
        (comp, title, author, cat, color, code, uid, borrowed, book_id),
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
    """Uji cepat ESP32 via MQTT: action = test_led | test_buzzer | clear."""
    if hw is None:
        return {"ok": False, "error": "Hardware manager belum aktif"}
    allowed = {"test_led", "test_buzzer", "clear"}
    if action not in allowed:
        return {"ok": False, "error": f"action harus salah satu dari: {sorted(allowed)}"}
    ok = hw.send_test(action=action, target_node=node)
    return {"ok": ok, "action": action, "node": node}


@app.post("/api/locate/{book_id}")
async def api_locate(book_id: int):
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

    state["active_book_id"] = book_id
    state["sess"] = "led"
    state["msg"] = ""
    state["cls"] = ""
    state["event_seq"] += 1
    state["last_log"] = f"cari <b>{book['title']}</b> → {book['comp']} (LED menyala)"
    if hw is not None:
        hw.on_search(book["comp"], uid=book["uid"] or "", title=book["title"] or "")
    await broadcast()
    return {"ok": True}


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
            hw.on_wrong_book(book["comp"])
    conn.close()
    await broadcast()
    return {"ok": True}


@app.post("/api/rfid-event/{uid}")
async def api_rfid_event(
    uid: str,
    reader: str = "RAK A",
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
