"""
LIBRA-TWIN v3.6 — Embedded AI/ML Engine (100% Edge-Ready for Raspberry Pi 5)
=============================================================================
Fitur AI/ML yang berjalan ringan & offline langsung di Raspberry Pi 5:
1. Multi-Intent Indonesian NLU + Conversation Context Memory:
   - Memahami sapaan, terima kasih, bantuan/cara pakai, daftar & jumlah katalog,
     cek isi rak tertentu, cek keberadaan buku di rak spesifik, pertanyaan detail
     (lokasi, status pinjam/tersedia, penulis, sinopsis), pencarian topik/penulis,
     rekomendasi berbasis mood, serta perintah Voice-to-Light (nyalakan/matikan).
   - Jujur & tidak halusinasi: jika buku/topik/rak tidak ada di database, AI
     menjawab langsung sesuai input user dan TIDAK memaksa skor kecocokan palsu
     atau menyalakan lampu untuk buku yang salah.
2. Indonesian Semantic & Fuzzy Search (TF-IDF + Cosine Similarity + Stemmer +
   Fuzzy SequenceMatcher + Lexicon Sinonim/Mood).
3. Vision Cover Analyzer (K-Means Dominant Color Extraction + Penyimpanan
   Sampul 3D + Klasifikasi Kategori ML) untuk Snap-to-Catalog & Snap-to-Find.
4. Optional Local LLM Hook (Ollama Qwen2.5 / Llama3.2) dengan instant fallback
   ke Deterministic Context-Aware RAG Responder (<15 ms).
"""

import base64
import difflib
import io
import json
import math
import os
import re
import time
import urllib.request
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

try:
    from PIL import Image
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

# Stopwords umum Bahasa Indonesia & Inggris untuk indexing/pencarian isi buku
STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "pada", "dengan",
    "adalah", "sebagai", "atau", "dalam", "tidak", "ada", "bisa", "juga", "saya",
    "aku", "kamu", "anda", "kita", "kami", "mereka", "nya", "ya", "dong", "nih",
    "sih", "lah", "deh", "tolong", "coba", "mau", "ingin", "lagi", "sedang",
    "buat", "tentang", "soal", "mengenai", "buku", "bukunya", "banget", "sekali",
    "the", "and", "for", "with", "about", "book", "books", "please", "find", "me",
    "a", "an", "of", "to", "in", "is", "are", "cari", "carikan", "cariin", "libra",
    "halo", "hai", "hello", "hi", "apa", "aja", "saja", "gak", "nggak", "enggak",
    "ga", "tak", "belum", "punya", "rekomendasi", "rekomendasiin", "rekomendasikan",
    "kasih", "tahu", "tau", "mana", "dimana", "rak", "raknya", "lampu", "lampunya",
    "warna", "nyalain", "nyalakan", "hidupkan", "hidupin", "tunjukkan", "tunjukin",
    "arahkan", "terus", "lalu", "sama", "dong", "kok", "kan", "yaa", "kah", "apakah",
    "siapa", "berapa", "jumlah", "daftar", "list", "semua", "seluruh", "koleksi",
    "katalog", "perpustakaan", "perpus", "sini", "disini", "tersedia", "dipinjam",
    "pinjam", "status", "lokasi", "letak", "tempat", "penulis", "pengarang", "karya",
    "karangan", "sinopsis", "ringkasan", "isi", "isinya", "cerita", "ceritain",
    "jelaskan", "jelasin", "detail", "info", "informasi", "saran", "sarankan",
    "pilihkan", "pilihin", "bacaan", "baca", "membaca", "judul", "judulnya", "tersebut",
    "itu", "ini", "tadi", "sekarang", "saat", "pakai", "gunakan", "bagaimana", "gimana",
}

# Kata yang tidak boleh dianggap sebagai nama buku/topik yang dicari saat ekstrak subjek
QUERY_FILLER_WORDS = STOPWORDS | {
    "pelangi", "rainbow", "rgb", "biru", "blue", "cyan", "kuning", "yellow",
    "emas", "gold", "amber", "oren", "oranye", "orange", "ungu", "purple",
    "violet", "lavender", "pink", "magenta", "rose", "hijau", "green", "mint",
    "emerald", "putih", "white", "netral", "terang", "merah", "muda", "gerak",
    "bergerak", "disko", "keren", "matikan", "matiin", "padamkan", "batal",
    "stop", "ambil", "fokus", "sorot", "cek", "lihat", "liat", "tampilkan",
    "tampilin", "sebutkan", "sebutin", "tanya", "nanya", "minta", "butuh",
    "perlu", "pengen", "ingin", "yuk", "mas", "mbak", "kak", "min",
    "bot", "ai", "asisten", "pustakawan", "yg", "dg", "dgn", "utk", "tdk",
    "ngga", "engga", "blm", "udah", "sudah", "masih", "bukan",
    "assalamualaikum", "assalamu", "alaikum", "selamat", "pagi", "siang",
    "sore", "malam", "permisi", "tes", "test", "terima", "makasih", "makasi",
    "thanks", "thank", "you", "thx", "oke", "ok", "siap", "mantap", "sip",
    "cara", "meminjam", "kembalikan", "mengembalikan", "balikin", "menggunakan",
    "bantuan", "help", "panduan", "tutorial", "fitur", "ngapain", "nama",
    "penulisnya", "pengarangnya", "sinopsisnya", "ringkasannya", "letaknya",
    "lokasinya", "statusnya", "kategorinya", "penerbitnya", "tahunnya",
    "kalo", "kalau", "misal", "misalnya", "punya", "memiliki", "disimpan",
    "ditaruh", "ditaro", "taruh", "letak", "tempatnya", "posisinya",
}

# Ekspansi semantik Bahasa Indonesia (menjembatani bahasa sehari-hari -> metadata buku)
SEMANTIC_SYNONYMS: Dict[str, List[str]] = {
    "stres": ["happy", "cemas", "stoik", "stoikisme", "filsafat", "tenang", "emosi", "pengembangan", "diri", "psikologi", "hidup"],
    "stress": ["happy", "cemas", "stoik", "stoikisme", "filsafat", "tenang", "emosi", "pengembangan", "diri", "psikologi", "hidup"],
    "cemas": ["happy", "stres", "overthinking", "stoik", "filsafat", "tenang", "emosi", "pengembangan", "diri"],
    "overthinking": ["happy", "cemas", "stres", "stoik", "filsafat", "tenang", "emosi", "pengembangan", "diri", "psikologi"],
    "capek": ["happy", "tenang", "motivasi", "semangat", "pengembangan", "diri", "hidup", "novel", "ringan"],
    "lelah": ["happy", "tenang", "motivasi", "semangat", "pengembangan", "diri", "hidup", "novel", "ringan"],
    "galau": ["happy", "cinta", "novel", "emosi", "psikologi", "filsafat", "kehidupan", "persahabatan", "pengembangan", "diri"],
    "sedih": ["happy", "bahagia", "senang", "motivasi", "pengembangan", "diri", "tenang", "hiburan"],
    "bete": ["happy", "bahagia", "senang", "hiburan", "pengembangan", "diri", "motivasi", "ringan"],
    "badmood": ["happy", "bahagia", "senang", "hiburan", "pengembangan", "diri", "motivasi", "tenang"],
    "kesel": ["happy", "tenang", "pengembangan", "diri", "emosi", "filsafat", "motivasi"],
    "kesal": ["happy", "tenang", "pengembangan", "diri", "emosi", "filsafat", "motivasi"],
    "marah": ["happy", "tenang", "pengembangan", "diri", "emosi", "filsafat", "psikologi"],
    "down": ["happy", "motivasi", "semangat", "pengembangan", "diri", "bahagia"],
    "murung": ["happy", "bahagia", "motivasi", "pengembangan", "diri", "senang"],
    "happy": ["happy", "bahagia", "senang", "pengembangan", "diri", "motivasi"],
    "bahagia": ["happy", "senang", "pengembangan", "diri", "motivasi", "hidup"],
    "senang": ["happy", "bahagia", "pengembangan", "diri", "motivasi"],
    "motivasi": ["semangat", "kebiasaan", "pengembangan", "diri", "sukses", "perjuangan", "hidup", "menghadapi", "happy"],
    "semangat": ["motivasi", "perjuangan", "pengembangan", "diri", "harapan", "mimpi", "happy"],
    "pengembangan": ["diri", "kebiasaan", "motivasi", "stoik", "hidup", "menghadapi", "mental", "mengerti"],
    "coding": ["python", "algoritma", "pemrograman", "clean", "code", "komputer", "perangkat", "lunak", "teknologi"],
    "ngoding": ["python", "algoritma", "pemrograman", "clean", "code", "komputer", "teknologi"],
    "pemrograman": ["python", "algoritma", "coding", "code", "komputer", "teknologi"],
    "program": ["python", "algoritma", "pemrograman", "clean", "code", "komputer", "teknologi"],
    "mikrokontroler": ["arduino", "mikro", "micro", "mikroprosesor", "embedded", "iot", "hardware", "antarmuka", "elektronika", "teknik", "digital"],
    "mikroprosesor": ["arduino", "mikro", "micro", "mikrokontroler", "embedded", "iot", "hardware", "antarmuka", "teknik"],
    "arduino": ["mikro", "micro", "mikroprosesor", "mikrokontroler", "embedded", "iot", "sensor", "teknik", "digital", "teknologi"],
    "iot": ["arduino", "internet", "things", "mqtt", "sensor", "embedded", "mikroprosesor", "teknologi"],
    "elektronika": ["arduino", "mikro", "micro", "mikrokontroler", "sensor", "teknik", "hardware"],
    "hardware": ["arduino", "mikro", "micro", "mikrokontroler", "sensor", "teknik"],
    "jaringan": ["internet", "things", "teknologi", "komunikasi", "data"],
    "novel": ["cerita", "kisah", "sastra", "fiksi", "persahabatan", "cinta", "perjuangan"],
    "sejarah": ["masa", "kolonial", "manusia", "sapiens", "nusantara", "bangsa"],
    "filsafat": ["stoikisme", "pemikiran", "pancasila", "hidup", "cemas"],
    "ekonomi": ["bisnis", "uang", "duit", "pasar", "inflasi", "keuangan", "saham", "investasi", "ternak"],
    "uang": ["duit", "saham", "investasi", "ekonomi", "keuangan", "bisnis", "ternak"],
    "duit": ["uang", "saham", "investasi", "ekonomi", "keuangan", "bisnis", "ternak"],
    "saham": ["investasi", "duit", "uang", "ternak", "keuangan", "ekonomi", "bisnis"],
    "investasi": ["saham", "duit", "uang", "ternak", "keuangan", "ekonomi", "bisnis"],
    "keuangan": ["saham", "investasi", "duit", "uang", "ekonomi", "bisnis"],
    "cuan": ["saham", "investasi", "duit", "uang", "bisnis", "ternak"],
    "inggris": ["english", "basic", "bahasa", "teacher"],
    "english": ["inggris", "basic", "bahasa", "teacher"],
    "bahasa": ["english", "basic", "inggris", "teacher"],
    "tekkom": ["doksli", "komputer", "teknologi", "arduino", "python"],
    "sains": ["fisika", "kimia", "matematika", "kalkulus", "alam"],
    "bangunan": ["arsitektur", "desain", "kayu", "tropis", "nusantara"],
}

# Pemetaan warna lampu dari ucapan / teks natural
COLOR_KEYWORDS: List[Tuple[List[str], str, str]] = [
    (["pelangi", "rainbow", "rgb", "warna-warni", "warna warni", "gerak", "bergerak", "disko"], "RAINBOW", "RGB Bergerak (Pelangi)"),
    (["biru", "blue", "cyan", "langit", "laut"], "#0EA5E9", "Biru Langit"),
    (["kuning", "yellow", "emas", "gold", "amber", "oren", "oranye", "orange"], "#F59E0B", "Kuning Hangat"),
    (["ungu", "purple", "violet", "lavender"], "#A855F7", "Ungu Lavender"),
    (["pink", "merah muda", "magenta", "rose"], "#EC4899", "Merah Muda"),
    (["hijau", "green", "mint", "emerald"], "#10B981", "Hijau Mint"),
    (["putih", "white", "netral", "terang"], "#FFE8B3", "Putih Hangat"),
]

# Deteksi mood pengunjung -> warna lampu psikologis + sapaan empatik + kata kunci semantik
MOOD_PROFILES: Dict[str, Dict[str, Any]] = {
    "badmood": {
        "triggers": [
            "mood jelek", "mood buruk", "mood turun", "mood hancur", "mood rusak",
            "mood kurang", "mood gak enak", "mood nggak enak", "mood ga enak",
            "bad mood", "badmood", "bete", "bt", "kesel", "kesal", "marah",
            "jengkel", "murung", "down", "sedih", "galau", "kecewa", "frustrasi",
            "lagi jelek", "lagi gak enak", "lagi nggak enak", "suasana hati jelek",
        ],
        "color": "#0EA5E9",
        "color_name": "Biru Langit",
        "empathy": "Wah, semoga suasana hatimu cepat membaik ya! Saya pilihkan bacaan yang cocok untuk mengangkat mood-mu.",
        "semantic_query": "happy bahagia senang pengembangan diri motivasi tenang",
    },
    "tenang": {
        "triggers": ["stres", "stress", "cemas", "overthinking", "capek", "lelah", "pusing", "penat", "burnout", "tertekan", "mumet", "jenuh"],
        "color": "#0EA5E9",
        "color_name": "Biru Langit",
        "empathy": "Sepertinya kamu sedang butuh bacaan yang menenangkan pikiran.",
        "semantic_query": "happy tenang pengembangan diri motivasi filsafat psikologi",
    },
    "semangat": {
        "triggers": ["mood bagus", "mood baik", "good mood", "senang", "bahagia", "happy", "gembira", "semangat", "motivasi", "produktif", "sukses", "bangkit", "fokus", "rajin", "juang"],
        "color": "#F59E0B",
        "color_name": "Kuning Hangat",
        "empathy": "Keren! Energi positifmu cocok dengan bacaan yang memicu semangat dan wawasan baru.",
        "semantic_query": "pengembangan diri motivasi happy teknologi python arduino investasi",
    },
    "eksplorasi": {
        "triggers": ["bosan", "bosen", "gabut", "kreatif", "seru", "unik", "penasaran", "kejutan", "random", "acak"],
        "color": "RAINBOW",
        "color_name": "RGB Bergerak (Pelangi)",
        "empathy": "Saatnya eksplorasi bacaan seru!",
        "semantic_query": "happy teknologi python arduino investasi saham pengembangan diri",
    },
    "santai": {
        "triggers": ["santai", "ringan", "hiburan", "sore", "istirahat", "healing", "rebahan", "refreshing"],
        "color": "#10B981",
        "color_name": "Hijau Mint",
        "empathy": "Pas sekali untuk waktu santai.",
        "semantic_query": "happy pengembangan diri ringan english hiburan",
    },
}

# Kata pengiring mood / pujian generik yang BUKAN nama topik buku spesifik
MOOD_AND_GENERIC_WORDS = {
    "mood", "suasana", "hati", "perasaan", "rasanya", "merasa", "jelek", "buruk",
    "hancur", "rusak", "turun", "kurang", "enak", "bad", "good", "bagus", "baik",
    "menarik", "seru", "keren", "favorit", "populer", "terbaik", "best", "rekomen",
    "recommended", "pilihan", "cocok", "pas", "hari", "malam", "pagi", "siang",
    "sore", "terserah", "bebas", "random", "acak",
}

# Kata kunci kategori untuk klasifikasi otomatis saat Scan Sampul AI
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "Teknologi": ["algoritma", "pemrograman", "code", "coding", "python", "java", "web", "data", "iot", "internet", "ai", "komputer", "software", "jaringan", "arduino", "micro", "mikro"],
    "Teknik": ["mikroprosesor", "mikrokontroler", "embedded", "digital", "elektro", "rangkaian", "robot", "sensor", "sistem", "mesin", "arsitektur"],
    "Pengembangan Diri": ["habit", "kebiasaan", "sukses", "mengerti", "hidup", "menit", "mental", "motivasi", "produktif", "mindset", "leadership", "diri", "berani"],
    "Filsafat": ["filsafat", "filosofi", "stoik", "teras", "logika", "etika", "pemikiran"],
    "Novel": ["novel", "laskar", "bumi", "laut", "luka", "menara", "cinta", "kisah", "pulang", "hujan", "senja", "rindu"],
    "Sejarah": ["sejarah", "sapiens", "nusantara", "perang", "kerajaan", "kolonial", "dunia"],
    "Sains": ["fisika", "kimia", "biologi", "kalkulus", "matematika", "astronomi", "sains"],
    "Ekonomi": ["ekonomi", "bisnis", "investasi", "keuangan", "saham", "manajemen", "marketing"],
    "Psikologi": ["psikologi", "emosi", "jiwa", "perilaku", "sosial", "pikiran"],
}

# Memori percakapan ringan per client_id (agar follow-up seperti "penulisnya siapa?" nyambung)
_CHAT_MEMORY: Dict[str, Dict[str, Any]] = {}
_MEMORY_TTL_SEC = 900.0


def _get_memory(client_id: str) -> Dict[str, Any]:
    now = time.time()
    mem = _CHAT_MEMORY.get(client_id)
    if not mem or (now - mem.get("ts", 0)) > _MEMORY_TTL_SEC:
        return {}
    return mem


def _set_memory(client_id: str, **kwargs: Any) -> None:
    if not client_id:
        return
    mem = _get_memory(client_id)
    mem.update(kwargs)
    mem["ts"] = time.time()
    _CHAT_MEMORY[client_id] = mem
    # Batasi ukuran memori agar hemat RAM di Raspberry Pi
    if len(_CHAT_MEMORY) > 200:
        oldest = sorted(_CHAT_MEMORY.items(), key=lambda kv: kv[1].get("ts", 0))[:50]
        for k, _ in oldest:
            _CHAT_MEMORY.pop(k, None)


def _stem_id(word: str) -> str:
    """Stemmer ringan Bahasa Indonesia agar bentuk imbuhan cocok dengan kata dasar."""
    w = word.lower()
    if len(w) <= 4:
        return w
    for suf in ("kannya", "annya", "nya", "kan", "lah", "kah", "pun"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            w = w[:-len(suf)]
            break
    for pref in ("meng", "meny", "mem", "men", "ber", "ter", "per", "di", "ke", "se"):
        if w.startswith(pref) and len(w) - len(pref) >= 4:
            w = w[len(pref):]
            break
    return w


def tokenize(text: str, expand_synonyms: bool = False) -> List[str]:
    raw_words = re.findall(r"[a-zA-Z0-9]+", (text or "").lower())
    tokens: List[str] = []
    for w in raw_words:
        if len(w) < 2 or w in STOPWORDS:
            continue
        tokens.append(w)
        st = _stem_id(w)
        if st != w and len(st) >= 3 and st not in STOPWORDS:
            tokens.append(st)
        if expand_synonyms:
            for key in (w, st):
                if key in SEMANTIC_SYNONYMS:
                    tokens.extend(SEMANTIC_SYNONYMS[key])
    return tokens


def _extract_shelf_codes(text: str) -> List[str]:
    """Ekstrak kode rak seperti 'RAK-A1', 'rak a2', 'A1', 'B3' dari kalimat user."""
    msg = (text or "").lower()
    found: List[str] = []
    # 1. Eksplisit menyebut 'rak <kode>'
    for m in re.finditer(r"\brak[\s\-_]*([a-z]\d{1,2})\b", msg):
        code = m.group(1).upper()
        if code not in found:
            found.append(code)
    # 2. Standalone kode rak umum (A1..F9) jika berdiri sendiri sebagai kata
    for m in re.finditer(r"\b([a-f]\d)\b", msg):
        code = m.group(1).upper()
        if code not in found:
            found.append(code)
    return found


def _extract_search_subject(message: str, shelf_codes: List[str]) -> str:
    """Ambil frasa inti yang sebenarnya dicari/ditanyakan user (untuk jawaban yang jujur & spesifik)."""
    s = (message or "").strip()
    # Hapus kode rak yang sudah diparsing terpisah
    for sc in shelf_codes:
        s = re.sub(rf"\b(?:rak[\s\-_]*)?{re.escape(sc)}\b", " ", s, flags=re.IGNORECASE)
    # Hapus tanda baca selain spasi & tanda hubung
    words = re.findall(r"[a-zA-Z0-9]+", s)
    meaningful = [w for w in words if w.lower() not in QUERY_FILLER_WORDS and len(w) >= 2]
    return " ".join(meaningful).strip()


def _book_corpus_text(book: Dict[str, Any]) -> str:
    title = book.get("title") or ""
    author = book.get("author") or ""
    cat = book.get("cat") or ""
    pub = book.get("publisher") or ""
    syn = book.get("synopsis") or ""
    p1t = book.get("page1_title") or ""
    p1 = book.get("page1_text") or ""
    return f"{title} {title} {author} {author} {cat} {cat} {pub} {syn} {p1t} {p1}"


def _build_tfidf(docs_tokens: List[List[str]]) -> Tuple[List[Dict[str, float]], Dict[str, float]]:
    n_docs = max(len(docs_tokens), 1)
    df: Counter = Counter()
    for toks in docs_tokens:
        for t in set(toks):
            df[t] += 1

    idf = {t: math.log((n_docs + 1.0) / (cnt + 1.0)) + 1.0 for t, cnt in df.items()}
    vectors: List[Dict[str, float]] = []
    for toks in docs_tokens:
        tf = Counter(toks)
        total = max(len(toks), 1)
        vec = {t: (cnt / total) * idf.get(t, 1.0) for t, cnt in tf.items()}
        vectors.append(vec)
    return vectors, idf


def _cosine_sim(v1: Dict[str, float], v2: Dict[str, float]) -> float:
    if not v1 or not v2:
        return 0.0
    common = set(v1.keys()) & set(v2.keys())
    if not common:
        return 0.0
    dot = sum(v1[k] * v2[k] for k in common)
    n1 = math.sqrt(sum(val * val for val in v1.values()))
    n2 = math.sqrt(sum(val * val for val in v2.values()))
    if n1 == 0 or n2 == 0:
        return 0.0
    return dot / (n1 * n2)


def _fuzzy_word_match(q_word: str, target_words: List[str]) -> float:
    """Kecocokan fuzzy untuk typo ringan (mis. 'pyton' -> 'python', 'arduno' -> 'arduino')."""
    if len(q_word) < 4 or not target_words:
        return 0.0
    best = 0.0
    for tw in target_words:
        if len(tw) < 3:
            continue
        if q_word == tw:
            return 1.0
        if len(q_word) >= 4 and (q_word in tw or tw in q_word):
            best = max(best, 0.88)
            continue
        # Hindari perbandingan kata yang panjangnya terlalu jauh berbeda
        if abs(len(q_word) - len(tw)) > 2:
            continue
        ratio = difflib.SequenceMatcher(None, q_word, tw).ratio()
        if ratio >= 0.78:
            best = max(best, ratio)
    return best


def semantic_search_books(
    query: str,
    books: List[Dict[str, Any]],
    top_k: int = 4,
    only_available: bool = False,
    allow_synonym_only: bool = True,
) -> List[Dict[str, Any]]:
    """Cari buku relevan menggunakan TF-IDF + Cosine Similarity + Fuzzy Title/Author Boost.
    Hanya mengembalikan buku yang benar-benar cocok (tidak pernah mengarang hasil acak).
    """
    if not books:
        return []

    q_lower = (query or "").strip().lower()
    raw_q_words = [
        w for w in re.findall(r"[a-z0-9]+", q_lower)
        if len(w) >= 2 and w not in QUERY_FILLER_WORDS
    ]
    if not raw_q_words:
        return []

    docs_tokens = [tokenize(_book_corpus_text(b), expand_synonyms=False) for b in books]
    vectors, idf = _build_tfidf(docs_tokens)

    q_tokens_raw = tokenize(" ".join(raw_q_words), expand_synonyms=False)
    q_tokens_exp = tokenize(" ".join(raw_q_words), expand_synonyms=allow_synonym_only)
    if not q_tokens_exp:
        return []

    q_tf = Counter(q_tokens_exp)
    q_total = max(len(q_tokens_exp), 1)
    q_vec = {t: (cnt / q_total) * idf.get(t, 1.4) for t, cnt in q_tf.items()}

    scored: List[Tuple[float, bool, Dict[str, Any]]] = []
    for b, b_vec in zip(books, vectors):
        if only_available and b.get("borrowed"):
            continue

        sim = _cosine_sim(q_vec, b_vec)
        title_l = (b.get("title") or "").lower()
        author_l = (b.get("author") or "").lower()
        cat_l = (b.get("cat") or "").lower()
        syn_l = (b.get("synopsis") or "").lower()

        title_words = [w for w in re.findall(r"[a-z0-9]+", title_l) if len(w) >= 2 and w not in STOPWORDS]
        author_words = [w for w in re.findall(r"[a-z0-9]+", author_l) if len(w) >= 2]
        cat_words = [w for w in re.findall(r"[a-z0-9]+", cat_l) if len(w) >= 2]
        meta_words = title_words + author_words + cat_words

        direct_boost = 0.0
        has_direct_hit = False

        # 1. Kecocokan frasa penuh judul atau penulis
        if title_l and len(title_l) >= 4 and title_l in q_lower:
            direct_boost += 0.85
            has_direct_hit = True
        if author_l and len(author_l) >= 4 and author_l in q_lower:
            direct_boost += 0.55
            has_direct_hit = True

        # 2. Kecocokan per kata (eksak + fuzzy typo) terhadap judul, penulis, kategori
        matched_q = 0.0
        for qw in raw_q_words:
            ft = _fuzzy_word_match(qw, title_words)
            fa = _fuzzy_word_match(qw, author_words)
            fc = _fuzzy_word_match(qw, cat_words)
            best_m = max(ft, fa * 0.92, fc * 0.85)
            if best_m >= 0.78:
                matched_q += best_m
                has_direct_hit = True
            elif len(qw) >= 4 and qw in syn_l:
                matched_q += 0.65
                has_direct_hit = True

        if raw_q_words and matched_q > 0:
            coverage = matched_q / len(raw_q_words)
            direct_boost += 0.55 * min(1.0, coverage)

        # 3. Kecocokan ekspansi semantik (sinonim / mood -> metadata buku)
        b_tok_set = set(b_vec.keys())
        syn_only_tokens = set(q_tokens_exp) - set(q_tokens_raw)
        syn_hits = len(syn_only_tokens & b_tok_set)
        sem_boost = min(0.38, syn_hits * 0.14) if (allow_synonym_only and syn_hits > 0) else 0.0

        # Jika tidak ada kecocokan langsung DAN tidak ada kecocokan sinonim/TF-IDF yang berarti -> lewati
        if not has_direct_hit and sim < 0.08 and syn_hits == 0:
            continue

        # Jika user menanyakan frasa multi-kata spesifik (mis. "harry potter", "fisika kuantum")
        # dan HANYA cocok kata generik lemah dari sinonim tanpa kecocokan langsung -> perketat
        final_score = min(0.99, sim * 1.35 + direct_boost + sem_boost)
        min_threshold = 0.16 if has_direct_hit else 0.24
        if final_score >= min_threshold:
            scored.append((final_score, has_direct_hit, b))

    scored.sort(key=lambda x: (-int(x[1]), -x[0], x[2].get("borrowed", 0), x[2].get("id", 0)))
    results = []
    for sc, direct, b in scored[:top_k]:
        results.append({
            **b,
            "ai_score": int(round(min(99, max(42, sc * 100)))),
            "direct_match": direct,
        })
    return results


def recommend_similar_books(book_id: int, books: List[Dict[str, Any]], top_k: int = 3) -> List[Dict[str, Any]]:
    """Rekomendasi buku serupa (Content-Based Filtering: TF-IDF Cosine Similarity)."""
    if len(books) <= 1:
        return []
    docs_tokens = [tokenize(_book_corpus_text(b), expand_synonyms=True) for b in books]
    vectors, _ = _build_tfidf(docs_tokens)

    target_idx = next((i for i, b in enumerate(books) if b.get("id") == book_id), None)
    if target_idx is None:
        return []

    target_book = books[target_idx]
    target_vec = vectors[target_idx]
    scored = []
    for i, b in enumerate(books):
        if i == target_idx:
            continue
        sim = _cosine_sim(target_vec, vectors[i])
        if b.get("cat") and b.get("cat") == target_book.get("cat"):
            sim += 0.25
        score_pct = int(round(min(98, max(28, sim * 100))))
        scored.append((sim, score_pct, b))

    scored.sort(key=lambda x: (-x[0], x[2].get("borrowed", 0)))
    return [{**b, "ai_score": pct} for _, pct, b in scored[:top_k]]


def _has_phrase(msg: str, phrases: List[str]) -> bool:
    for p in phrases:
        if " " in p:
            if p in msg:
                return True
        else:
            if re.search(rf"\b{re.escape(p)}\b", msg):
                return True
    return False


def parse_user_intent(message: str) -> Dict[str, Any]:
    """Ekstrak niat, detail pertanyaan, kode rak, warna lampu, mood, & subjek pencarian."""
    msg = (message or "").strip().lower()
    shelf_codes = _extract_shelf_codes(msg)
    subject = _extract_search_subject(message, shelf_codes)

    # 1. Warna lampu spesifik
    chosen_color: Optional[str] = None
    chosen_color_name: Optional[str] = None
    for kws, col_val, col_name in COLOR_KEYWORDS:
        if _has_phrase(msg, kws):
            chosen_color = col_val
            chosen_color_name = col_name
            break

    # 2. Mood pengunjung (cek trigger frasa/kata + pola fleksibel "mood ... jelek/buruk/bagus")
    detected_mood: Optional[str] = None
    mood_info: Optional[Dict[str, Any]] = None
    for m_key, m_cfg in MOOD_PROFILES.items():
        if _has_phrase(msg, m_cfg["triggers"]):
            detected_mood = m_key
            mood_info = m_cfg
            break
    if detected_mood is None and _has_phrase(msg, ["mood", "suasana hati", "perasaan"]):
        if _has_phrase(msg, ["jelek", "buruk", "turun", "hancur", "rusak", "kurang", "gak enak", "nggak enak", "ga enak", "tidak enak", "anjlok", "kacau"]):
            detected_mood = "badmood"
            mood_info = MOOD_PROFILES["badmood"]
        elif _has_phrase(msg, ["bagus", "baik", "enak", "oke", "mantap", "cerah"]):
            detected_mood = "semangat"
            mood_info = MOOD_PROFILES["semangat"]
    if mood_info and chosen_color is None:
        chosen_color = mood_info["color"]
        chosen_color_name = mood_info["color_name"]

    # 3. Cek cancel / matikan lampu
    if _has_phrase(msg, ["matikan lampu", "matiin lampu", "padamkan", "batal cari", "batal antre", "stop lampu", "matikan semua lampu"]):
        action = "cancel"
        sub_intent = "cancel"
    # 4. Cek sapaan murni (tanpa pertanyaan/topik buku)
    elif (
        _has_phrase(msg, ["halo", "hai", "hello", "hi", "selamat pagi", "selamat siang", "selamat sore", "selamat malam", "assalamualaikum", "assalamu'alaikum", "permisi", "pagi", "siang", "sore", "malam", "tes", "test"])
        and not subject
        and not shelf_codes
        and not _has_phrase(msg, ["buku", "rak", "lampu", "rekomendasi", "pinjam", "cari"])
    ):
        action = "chat"
        sub_intent = "greeting"
    # 5. Cek ucapan terima kasih / penutup murni
    elif (
        _has_phrase(msg, ["terima kasih", "makasih", "makasi", "thanks", "thank you", "thx", "oke makasih", "siap makasih", "mantap", "keren banget", "bagus banget"])
        and not subject
        and not shelf_codes
        and not _has_phrase(msg, ["cari", "buku", "rak", "lampu", "nyalain", "nyalakan"])
    ):
        action = "chat"
        sub_intent = "thanks"
    # 6. Cek pertanyaan bantuan / identitas / cara pakai sistem LIBRA-TWIN
    elif _has_phrase(msg, [
        "siapa kamu", "kamu siapa", "nama kamu", "kamu bisa apa", "bisa ngapain",
        "cara pakai", "cara menggunakan", "cara pinjam", "cara meminjam",
        "cara kembalikan", "cara mengembalikan", "cara balikin", "gimana cara",
        "bagaimana cara", "bantuan", "help", "fitur apa", "panduan", "tutorial",
    ]) and not subject:
        action = "chat"
        sub_intent = "help"
    # 7. Cek perintah nyalakan lampu / arahkan ke rak
    elif _has_phrase(msg, ["nyalain", "nyalakan", "hidupkan", "hidupin", "sorot", "arahkan", "tunjukkan rak", "tunjukin rak", "nyala lampu", "ganti warna lampu", "ubah warna lampu"]) or (
        "lampu" in msg and _has_phrase(msg, ["cari", "buku", "rak", "warna", "pelangi", "biru", "kuning", "hijau", "ungu", "pink", "putih", "oranye", "oren"])
    ):
        action = "locate"
        sub_intent = "locate"
    # 8. Cek pertanyaan katalog / daftar semua buku / jumlah / status tersedia atau dipinjam
    elif (
        not subject
        and not shelf_codes
        and (
            _has_phrase(msg, [
                "buku apa aja", "buku apa saja", "ada buku apa", "daftar buku",
                "list buku", "semua buku", "seluruh buku", "katalog", "koleksi buku",
                "berapa buku", "berapa jumlah", "jumlah buku", "total buku",
                "yang tersedia", "buku tersedia", "sedang dipinjam", "yang dipinjam",
                "buku dipinjam", "rak apa aja", "rak apa saja", "ada rak apa",
            ])
        )
    ):
        action = "info"
        if _has_phrase(msg, ["sedang dipinjam", "yang dipinjam", "buku dipinjam"]):
            sub_intent = "list_borrowed"
        elif _has_phrase(msg, ["yang tersedia", "buku tersedia"]):
            sub_intent = "list_available"
        elif _has_phrase(msg, ["berapa", "jumlah", "total"]):
            sub_intent = "count_catalog"
        elif _has_phrase(msg, ["rak apa aja", "rak apa saja", "ada rak apa"]):
            sub_intent = "list_shelves"
        else:
            sub_intent = "list_all"
    # 9. Cek pertanyaan isi rak tertentu (tanpa judul/topik buku lain)
    elif shelf_codes and not subject and not _has_phrase(msg, ["nyalain", "nyalakan", "hidupkan"]):
        action = "info"
        sub_intent = "shelf_query"
    # 10. Cek pertanyaan detail tentang buku tertentu (penulis / lokasi / ketersediaan / sinopsis)
    elif _has_phrase(msg, ["siapa penulis", "siapa pengarang", "penulisnya", "pengarangnya", "karya siapa", "ditulis siapa", "yang nulis"]):
        action = "info"
        sub_intent = "ask_author"
    elif _has_phrase(msg, ["sinopsis", "sinopsisnya", "ringkasan", "ringkasannya", "isinya apa", "isinya", "tentang apa", "bahas apa", "ceritain", "ceritakan", "menceritakan apa", "jelasin isi", "jelaskan isi"]):
        action = "info"
        sub_intent = "ask_synopsis"
    elif _has_phrase(msg, ["di rak mana", "rak mana", "ada di rak", "lokasi", "letaknya", "dimana", "di mana"]) and (subject or _has_phrase(msg, ["bukunya", "buku itu", "buku tersebut", "buku ini", "nya"])):
        action = "info"
        sub_intent = "ask_location"
    elif _has_phrase(msg, ["tersedia", "dipinjam", "kosong", "ready", "masih ada", "ada gak", "ada nggak", "ada ga", "ada tidak", "punya buku", "apakah ada"]) and (subject or shelf_codes):
        action = "info"
        sub_intent = "ask_availability"
    # 11. Cek permintaan rekomendasi umum / berdasarkan mood / pujian generik ("ada buku bagus gak?")
    elif (
        _has_phrase(msg, ["rekomendasi", "rekomendasiin", "rekomendasikan", "rekomen", "saran bacaan", "saran buku", "sarankan", "bingung mau baca", "baca apa ya", "kasih saran", "pilihin buku", "pilihkan buku"])
        or (detected_mood is not None and not _has_phrase(msg, ["nyalain", "nyalakan", "hidupkan"]))
        or (bool(subject) and all(w.lower() in MOOD_AND_GENERIC_WORDS for w in subject.split()) and _has_phrase(msg, ["buku", "bacaan", "baca"]))
    ):
        action = "recommend"
        sub_intent = "mood_or_recommend"
    # 12. Pencarian buku/topik spesifik atau pertanyaan bebas
    else:
        action = "search"
        sub_intent = "search_book"

    # Deteksi apakah kalimat menyebut kata rujukan ke buku sebelumnya ("bukunya", "penulisnya", "lampunya", "itu")
    refers_previous = (not subject) and _has_phrase(msg, [
        "bukunya", "buku itu", "buku tersebut", "buku ini", "buku tadi",
        "lampunya", "raknya", "penulisnya", "pengarangnya", "sinopsisnya",
        "isinya", "letaknya", "lokasinya", "statusnya", "yang tadi", "itu",
    ])

    return {
        "action": action,
        "sub_intent": sub_intent,
        "color": chosen_color,
        "color_name": chosen_color_name,
        "mood": detected_mood,
        "mood_info": mood_info,
        "shelf_codes": shelf_codes,
        "subject": subject,
        "refers_previous": refers_previous,
    }


def _format_card(b: Dict[str, Any], score: Optional[int] = None, badge: Optional[str] = None) -> Dict[str, Any]:
    return {
        "id": b["id"],
        "title": b["title"],
        "author": b["author"],
        "comp": b["comp"],
        "cat": b.get("cat", ""),
        "borrowed": b.get("borrowed", 0),
        "color": b.get("color", "#973311"),
        "ai_score": score,
        "badge": badge,
    }


def _catalog_summary_text(books: List[Dict[str, Any]]) -> str:
    if not books:
        return "Saat ini belum ada buku yang terdaftar di katalog."
    items = [
        f"“{b['title']}” ({b['author']}, RAK-{b['comp']}, {'Dipinjam' if b.get('borrowed') else 'Tersedia'})"
        for b in books[:6]
    ]
    more = f", dan {len(books) - 6} buku lainnya" if len(books) > 6 else ""
    return "; ".join(items) + more


def _active_shelves_text(books: List[Dict[str, Any]]) -> str:
    shelves = sorted({str(b.get("comp", "")).upper() for b in books if b.get("comp")})
    if not shelves:
        return "belum ada rak yang terisi"
    return ", ".join(f"RAK-{s}" for s in shelves)


def _looks_library_related(message: str, intent: Dict[str, Any]) -> bool:
    msg = (message or "").lower()
    if intent["shelf_codes"] or intent["mood"] or intent["color"]:
        return True
    lib_hints = [
        "buku", "novel", "komik", "majalah", "jurnal", "skripsi", "modul", "katalog",
        "rak", "perpus", "perpustakaan", "baca", "bacaan", "pinjam", "kembalikan",
        "penulis", "pengarang", "karya", "judul", "sinopsis", "lampu", "led", "rfid",
        "cari", "carikan", "cariin", "rekomendasi", "saran", "tersedia", "ada",
        "punya", "python", "arduino", "mikro", "teknologi", "sains", "sejarah",
        "filsafat", "ekonomi", "psikologi", "matematika", "fisika", "kimia", "biologi",
        "coding", "program", "iot", "antre", "antrean",
    ]
    return _has_phrase(msg, lib_hints)


def _try_ollama_reply(
    user_message: str,
    books: List[Dict[str, Any]],
    matches: List[Dict[str, Any]],
    intent: Dict[str, Any],
) -> Optional[str]:
    """Hook opsional ke Ollama lokal di Raspberry Pi 5 (jika LIBRA_OLLAMA_URL di-set & aktif)."""
    ollama_url = os.getenv("LIBRA_OLLAMA_URL", "").strip()
    ollama_model = os.getenv("LIBRA_OLLAMA_MODEL", "qwen2.5:1.5b").strip()
    if not ollama_url:
        return None
    full_catalog = "\n".join(
        f"- {b['title']} | Penulis: {b['author']} | Kategori: {b.get('cat','-')} | RAK-{b['comp']} | "
        f"{'Sedang Dipinjam' if b.get('borrowed') else 'Tersedia'} | Sinopsis: {(b.get('synopsis') or '-')[:120]}"
        for b in books[:20]
    ) or "(Katalog kosong)"
    matched_txt = ", ".join(f"“{b['title']}” (RAK-{b['comp']})" for b in matches[:3]) or "TIDAK ADA YANG COCOK"
    prompt = (
        "Kamu adalah Libra, asisten pustakawan AI ramah di LIBRA-TWIN (Telkom University Surabaya).\n"
        "ATURAN WAJIB:\n"
        "1. Jawab langsung apa yang ditanyakan/diinputkan pengguna dalam 1-3 kalimat Bahasa Indonesia natural.\n"
        "2. HANYA gunakan data katalog di bawah ini. JANGAN mengarang buku.\n"
        "3. Jika buku/topik/rak yang diminta pengguna TIDAK ADA di katalog, katakan dengan jujur terlebih dahulu bahwa buku/topik tersebut belum ada di katalog, baru boleh sebutkan singkat koleksi yang tersedia.\n"
        f"\nKATALOG SAAT INI ({len(books)} buku):\n{full_catalog}\n"
        f"Hasil pencocokan untuk pertanyaan ini: {matched_txt}\n"
        f"Pertanyaan pengunjung: {user_message}\nJawaban:"
    )
    payload = json.dumps({"model": ollama_model, "prompt": prompt, "stream": False}).encode("utf-8")
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=6.0) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            txt = (data.get("response") or "").strip()
            return txt or None
    except Exception:
        return None


def build_ai_chat_response(
    message: str,
    books: List[Dict[str, Any]],
    active_sessions: Dict[str, Any],
    client_id: str = "default",
) -> Dict[str, Any]:
    """Otak utama Jarvis Pustakawan AI (Multi-Intent NLU + Context Memory + Honest RAG + Action Trigger)."""
    t0 = time.perf_counter()
    msg_clean = (message or "").strip()
    intent = parse_user_intent(msg_clean)
    sub = intent["sub_intent"]
    shelf_codes: List[str] = intent["shelf_codes"]
    subject: str = intent["subject"]
    mem = _get_memory(client_id)

    def _resp(
        reply: str,
        cards: List[Dict[str, Any]],
        target_book: Optional[Dict[str, Any]] = None,
        action_override: Optional[str] = None,
        engine: str = "libra-nlu-rag",
    ) -> Dict[str, Any]:
        return {
            "reply": reply,
            "intent": {
                "action": action_override or intent["action"],
                "sub_intent": sub,
                "color": intent["color"],
                "color_name": intent["color_name"],
                "mood": intent["mood"],
            },
            "matches": cards,
            "target_book": target_book,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "engine": engine,
        }

    # --- 1. BATAL / MATIKAN LAMPU ---
    if intent["action"] == "cancel":
        return _resp("Baik, lampu panduan dan antrean pencarian Anda sudah saya padamkan.", [], action_override="cancel")

    # --- 2. SAPAAN / TERIMA KASIH / BANTUAN ---
    if sub == "greeting":
        avail_cnt = sum(1 for b in books if not b.get("borrowed"))
        is_salam = "assalam" in msg_clean.lower()
        open_txt = "Waalaikumsalam!" if is_salam else "Halo!"
        reply = (
            f"{open_txt} Saya Libra AI, asisten perpustakaan LIBRA-TWIN. "
            f"Saat ini ada {len(books)} buku di katalog ({avail_cnt} tersedia di {_active_shelves_text(books)}). "
            f"Kamu bisa tanya daftar buku, cek lokasi rak, minta rekomendasi, atau langsung bilang “nyalain lampu buku ...”!"
        )
        return _resp(reply, [])

    if sub == "thanks":
        return _resp("Sama-sama! Kalau butuh cari buku lain, cek rak, atau menyalakan lampu panduan, tinggal tanya lagi ya.", [])

    if sub == "help":
        ml = msg_clean.lower()
        if any(k in ml for k in ["pinjam", "meminjam"]):
            reply = (
                "Cara meminjam buku di LIBRA-TWIN:\n"
                "1. Cari buku di katalog atau lewat Libra AI, lalu nyalakan lampu panduan rak.\n"
                "2. Ambil buku di kompartemen rak yang menyala.\n"
                "3. Tempelkan stiker RFID buku ke pembaca RFID di sisi rak — LED akan berkedip dan status buku otomatis berubah menjadi Dipinjam."
            )
        elif any(k in ml for k in ["kembalikan", "mengembalikan", "balikin"]):
            reply = (
                "Cara mengembalikan buku:\n"
                "Letakkan buku kembali ke rak lalu tempelkan stiker RFID buku ke pembaca RFID di rak tujuan. "
                "Lampu LED akan menyala hijau dan status di web otomatis kembali Tersedia (bahkan jika diletakkan di rak berbeda, lokasinya otomatis diperbarui!)."
            )
        else:
            reply = (
                "Saya Libra AI, asisten pustakawan digital LIBRA-TWIN. Ini yang bisa saya bantu:\n"
                "• Cek daftar buku, isi rak tertentu (mis. “di rak A1 ada buku apa?”), atau jumlah koleksi.\n"
                "• Cek lokasi, penulis, sinopsis, dan ketersediaan buku tertentu.\n"
                "• Rekomendasi buku sesuai topik atau mood.\n"
                "• Nyalakan / padamkan lampu LED rak (mis. “nyalain lampu buku Python warna pelangi”)."
            )
        return _resp(reply, [])

    # Jika katalog kosong sama sekali
    if not books:
        return _resp("Maaf, saat ini belum ada buku yang terdaftar di database perpustakaan.", [])

    # --- 3. INFORMASI KATALOG & RAK ---
    if sub in ("list_all", "list_available", "list_borrowed", "count_catalog", "list_shelves"):
        avail = [b for b in books if not b.get("borrowed")]
        borrowed = [b for b in books if b.get("borrowed")]

        if sub == "list_borrowed":
            if not borrowed:
                return _resp(
                    f"Saat ini tidak ada buku yang sedang dipinjam. Seluruh {len(books)} buku dalam katalog berstatus Tersedia.",
                    [],
                )
            lines = "\n".join(f"• {b['title']} ({b['author']}) — RAK-{b['comp']}" for b in borrowed)
            return _resp(
                f"Ada {len(borrowed)} buku yang sedang dipinjam saat ini:\n{lines}",
                [_format_card(b, score=None, badge="Dipinjam") for b in borrowed],
            )

        if sub == "list_available":
            if not avail:
                return _resp(f"Saat ini seluruh {len(books)} buku di katalog sedang dipinjam.", [])
            lines = "\n".join(f"• {b['title']} ({b['author']}) — RAK-{b['comp']}" for b in avail)
            return _resp(
                f"Saat ini ada {len(avail)} buku yang tersedia di rak:\n{lines}",
                [_format_card(b, score=None, badge="Tersedia") for b in avail],
            )

        if sub == "count_catalog":
            reply = (
                f"Saat ini terdapat total {len(books)} buku di katalog LIBRA-TWIN: "
                f"{len(avail)} buku Tersedia dan {len(borrowed)} buku sedang Dipinjam, "
                f"tersebar di {_active_shelves_text(books)}."
            )
            return _resp(reply, [_format_card(b, score=None, badge=f"RAK-{b['comp']}") for b in books[:6]])

        if sub == "list_shelves":
            by_shelf: Dict[str, List[Dict[str, Any]]] = {}
            for b in books:
                by_shelf.setdefault(str(b.get("comp", "")).upper(), []).append(b)
            lines = "\n".join(
                f"• RAK-{s}: {len(bs)} buku ({', '.join(x['title'] for x in bs)})"
                for s, bs in sorted(by_shelf.items())
            )
            return _resp(f"Rak yang saat ini berisi koleksi adalah:\n{lines}", [])

        # list_all
        lines = "\n".join(
            f"• {b['title']} — {b['author']} (RAK-{b['comp']}, {'Dipinjam' if b.get('borrowed') else 'Tersedia'})"
            for b in books
        )
        return _resp(
            f"Saat ini ada {len(books)} buku di katalog perpustakaan ({len(avail)} tersedia, {len(borrowed)} dipinjam):\n{lines}",
            [_format_card(b, score=None, badge=f"RAK-{b['comp']}") for b in books],
        )

    # --- 4. PERTANYAAN ISI RAK TERTENTU (mis. "di rak A1 ada buku apa?" / "isi rak B2") ---
    if sub == "shelf_query":
        sc = shelf_codes[0]
        shelf_books = [b for b in books if str(b.get("comp", "")).upper() == sc]
        if not shelf_books:
            return _resp(
                f"Di RAK-{sc} saat ini belum ada buku yang terdaftar di database. "
                f"Rak yang memiliki koleksi saat ini adalah {_active_shelves_text(books)}.",
                [],
            )
        _set_memory(client_id, last_book_id=shelf_books[0]["id"], last_shelf=sc)
        lines = "\n".join(
            f"• {b['title']} ({b['author']}) — {'Sedang Dipinjam' if b.get('borrowed') else 'Tersedia'}"
            for b in shelf_books
        )
        return _resp(
            f"Di RAK-{sc} terdapat {len(shelf_books)} buku:\n{lines}",
            [_format_card(b, score=None, badge=f"RAK-{sc}") for b in shelf_books],
        )

    # --- 5. RESOLUSI BUKU TARGET (pencarian + dukungan konteks buku sebelumnya) ---
    # Cek apakah user merujuk ke buku yang baru dibahas sebelumnya
    context_book: Optional[Dict[str, Any]] = None
    if intent["refers_previous"] and mem.get("last_book_id") is not None:
        context_book = next((b for b in books if b["id"] == mem["last_book_id"]), None)

    search_query = subject if subject else msg_clean
    allow_syn = (sub == "mood_or_recommend") or (len(subject.split()) <= 3)
    matches = semantic_search_books(search_query, books, top_k=4, allow_synonym_only=allow_syn)

    # Jika user menyebut rak spesifik saat mencari/menyalakan lampu tanpa judul buku (mis. "nyalain lampu rak A1")
    if intent["action"] == "locate" and shelf_codes and not subject:
        sc = shelf_codes[0]
        shelf_books = [b for b in books if str(b.get("comp", "")).upper() == sc]
        if not shelf_books:
            return _resp(
                f"Maaf, tidak ada buku di RAK-{sc} sehingga lampu tidak bisa dinyalakan. "
                f"Rak yang tersedia saat ini adalah {_active_shelves_text(books)}.",
                [],
                action_override="info",
            )
        avail_on_shelf = [b for b in shelf_books if not b.get("borrowed")]
        if not avail_on_shelf:
            return _resp(
                f"Semua buku di RAK-{sc} saat ini sedang dipinjam, jadi lampu panduan tidak dinyalakan.",
                [_format_card(b, score=None, badge="Dipinjam") for b in shelf_books],
                action_override="info",
            )
        tb = avail_on_shelf[0]
        _set_memory(client_id, last_book_id=tb["id"], last_shelf=sc)
        col_txt = f" dengan warna {intent['color_name']}" if intent.get("color_name") else ""
        occ = active_sessions.get(tb["comp"])
        if occ:
            reply = (
                f"RAK-{sc} (buku “{tb['title']}”) sedang dipakai pengunjung lain, "
                f"jadi Anda saya masukkan ke antrean otomatis{col_txt}."
            )
        else:
            reply = f"Siap! Lampu RAK-{sc} langsung saya nyalakan{col_txt} (koleksi di rak ini: “{tb['title']}”)."
        return _resp(reply, [_format_card(b, score=None, badge=f"RAK-{sc}") for b in shelf_books], target_book=tb)

    # Jika pakai rujukan ke buku sebelumnya dan tidak ada subjek baru
    if not matches and context_book is not None:
        matches = [{**context_book, "ai_score": 100, "direct_match": True}]

    top_book = matches[0] if matches else None

    # --- 6. PERTANYAAN DETAIL TENTANG BUKU (penulis / lokasi / ketersediaan / sinopsis) ---
    if sub in ("ask_author", "ask_location", "ask_availability", "ask_synopsis"):
        if not top_book:
            asked = f"“{subject}”" if subject else "yang Anda maksud"
            if shelf_codes and subject:
                sc = shelf_codes[0]
                reply = (
                    f"Maaf, buku {asked} tidak ditemukan di RAK-{sc} maupun di seluruh katalog perpustakaan saat ini. "
                    f"Koleksi yang ada di database saat ini ({len(books)} buku): {_catalog_summary_text(books)}."
                )
            else:
                reply = (
                    f"Maaf, saya tidak menemukan buku {asked} di katalog perpustakaan saat ini. "
                    f"Koleksi yang tersedia saat ini ({len(books)} buku): {_catalog_summary_text(books)}."
                )
            return _resp(reply, [])

        _set_memory(client_id, last_book_id=top_book["id"], last_shelf=top_book["comp"])
        status_txt = "sedang dipinjam" if top_book.get("borrowed") else "tersedia"
        card = [_format_card(top_book, score=top_book.get("ai_score"))]

        # Kasus khusus: user bertanya apakah buku X ada di RAK-Y (cek silang rak!)
        if shelf_codes and sub in ("ask_location", "ask_availability"):
            asked_sc = shelf_codes[0]
            actual_sc = str(top_book.get("comp", "")).upper()
            if asked_sc != actual_sc:
                reply = (
                    f"Buku “{top_book['title']}” (karya {top_book['author']}) tidak berada di RAK-{asked_sc}, "
                    f"melainkan ada di RAK-{actual_sc} dengan status {status_txt}."
                )
            else:
                reply = (
                    f"Ya, buku “{top_book['title']}” (karya {top_book['author']}) memang berada di RAK-{actual_sc} "
                    f"dan saat ini berstatus {status_txt}."
                )
            return _resp(reply, card)

        if sub == "ask_author":
            reply = (
                f"Penulis buku “{top_book['title']}” adalah {top_book['author']} "
                f"(kategori {top_book.get('cat') or 'Umum'}, lokasi RAK-{top_book['comp']}, status {status_txt})."
            )
            return _resp(reply, card)

        if sub == "ask_location":
            reply = (
                f"Buku “{top_book['title']}” karya {top_book['author']} berada di RAK-{top_book['comp']} "
                f"dan saat ini {status_txt}."
                + ("" if top_book.get("borrowed") else " Klik tombol Lampu jika ingin langsung menyalakan panduan LED raknya.")
            )
            return _resp(reply, card)

        if sub == "ask_availability":
            if top_book.get("borrowed"):
                reply = (
                    f"Buku “{top_book['title']}” (karya {top_book['author']}) ada di katalog pada RAK-{top_book['comp']}, "
                    f"tetapi saat ini sedang dipinjam."
                )
            else:
                reply = (
                    f"Ya, buku “{top_book['title']}” (karya {top_book['author']}) tersedia di RAK-{top_book['comp']}. "
                    f"Kamu bisa langsung klik tombol Lampu untuk menyalakan panduan LED di raknya!"
                )
            return _resp(reply, card)

        if sub == "ask_synopsis":
            syn = (top_book.get("synopsis") or "").strip()
            p1 = (top_book.get("page1_text") or "").strip()
            desc = syn or (p1[:220] + ("..." if len(p1) > 220 else "")) or "Belum ada sinopsis tercatat di database."
            reply = (
                f"“{top_book['title']}” (karya {top_book['author']}, kategori {top_book.get('cat') or 'Umum'}, RAK-{top_book['comp']}):\n"
                f"{desc}"
            )
            return _resp(reply, card)

    # --- 7. PERINTAH LOCATE / NYALAKAN LAMPU ---
    if intent["action"] == "locate":
        if not top_book:
            if subject:
                reply = (
                    f"Maaf, buku “{subject}” tidak ditemukan di database perpustakaan, "
                    f"sehingga lampu rak tidak saya nyalakan. "
                    f"Buku yang tersedia saat ini: {_catalog_summary_text(books)}."
                )
            else:
                reply = (
                    f"Buku mana yang ingin dinyalakan lampunya? Sebutkan judul buku atau kode raknya "
                    f"(mis. “nyalain lampu buku {books[0]['title']}” atau “nyalain lampu rak {books[0]['comp']}”)."
                )
            return _resp(reply, [], target_book=None, action_override="info")

        _set_memory(client_id, last_book_id=top_book["id"], last_shelf=top_book["comp"])
        if top_book.get("borrowed"):
            reply = (
                f"Saya menemukan “{top_book['title']}” (karya {top_book['author']}) di katalog RAK-{top_book['comp']}, "
                f"tetapi buku ini sedang dipinjam sehingga lampu rak tidak saya nyalakan."
            )
            return _resp(reply, [_format_card(top_book, score=top_book.get("ai_score"))], target_book=None, action_override="info")

        # Jika user juga menyebut rak tertentu tapi bukunya ada di rak lain, beri tahu jelas
        col_txt = f" dengan warna {intent['color_name']}" if intent.get("color_name") else ""
        shelf_note = ""
        if shelf_codes and shelf_codes[0] != str(top_book["comp"]).upper():
            shelf_note = f" (Catatan: buku ini berada di RAK-{top_book['comp']}, bukan RAK-{shelf_codes[0]}.) "

        occ = active_sessions.get(top_book["comp"])
        if occ:
            reply = (
                f"Saya menemukan “{top_book['title']}” karya {top_book['author']} di RAK-{top_book['comp']}.{shelf_note} "
                f"Karena RAK-{top_book['comp']} sedang dipakai pengunjung lain, Anda saya masukkan ke antrean otomatis{col_txt}."
            )
        else:
            reply = (
                f"Saya menemukan “{top_book['title']}” karya {top_book['author']} di RAK-{top_book['comp']}.{shelf_note} "
                f"Lampu RAK-{top_book['comp']} langsung saya nyalakan{col_txt}!"
            )
        return _resp(
            reply,
            [_format_card(b, score=b.get("ai_score")) for b in matches[:3]],
            target_book=top_book,
        )

    # --- 8. REKOMENDASI UMUM / BERDASARKAN MOOD ---
    if sub == "mood_or_recommend":
        mood_info = intent.get("mood_info")
        empathy = (mood_info["empathy"] + " ") if mood_info else ""
        avail_books = [b for b in books if not b.get("borrowed")] or books

        # Pisahkan kata mood/generik dari topik buku spesifik (mis. "mood jelek" -> bukan topik buku,
        # sedangkan "rekomendasi buku masak" -> topik spesifik "masak")
        mood_trigger_words = set()
        if mood_info:
            for tr in mood_info.get("triggers", []):
                mood_trigger_words.update(tr.split())
        rem_words = [
            w for w in subject.split()
            if w.lower() not in mood_trigger_words and w.lower() not in MOOD_AND_GENERIC_WORDS
        ]
        non_mood_subject = " ".join(rem_words).strip()

        # Jika ada topik spesifik (mis. "rekomendasi buku python" vs "rekomendasi buku masak"), cari khusus topik itu dulu
        if non_mood_subject:
            topic_matches = semantic_search_books(non_mood_subject, books, top_k=3, allow_synonym_only=True)
        elif mood_info and mood_info.get("semantic_query"):
            # Gunakan profil semantik mood agar buku yang relevan (mis. bertema happy / pengembangan diri) naik ke atas
            topic_matches = semantic_search_books(mood_info["semantic_query"], books, top_k=3, only_available=True, allow_synonym_only=True)
        else:
            topic_matches = matches

        # Coba Ollama dulu jika diaktifkan
        llm_reply = _try_ollama_reply(msg_clean, books, topic_matches, intent)
        if llm_reply:
            cards = (
                [_format_card(b, score=b.get("ai_score")) for b in topic_matches[:3]]
                if topic_matches
                else [_format_card(b, score=None, badge="Tersedia") for b in avail_books[:3]]
            )
            return _resp(llm_reply, cards, engine="ollama-local-rag")

        if non_mood_subject and not topic_matches:
            reply = (
                f"Maaf, saat ini belum ada buku bertopik “{non_mood_subject}” di katalog perpustakaan kami. "
                f"Sebagai alternatif, berikut koleksi yang sedang tersedia ({len(avail_books)} buku):"
            )
            return _resp(reply, [_format_card(b, score=None, badge="Tersedia") for b in avail_books[:3]])

        if topic_matches:
            _set_memory(client_id, last_book_id=topic_matches[0]["id"], last_shelf=topic_matches[0]["comp"])
            tb = topic_matches[0]
            status_txt = "sedang dipinjam" if tb.get("borrowed") else f"tersedia di RAK-{tb['comp']}"
            extra = f" Ada juga {len(topic_matches) - 1} pilihan lain di bawah." if len(topic_matches) > 1 else ""
            score_note = f"kecocokan {tb['ai_score']}%, " if non_mood_subject else ""
            reply = (
                f"{empathy}Saya merekomendasikan “{tb['title']}” karya {tb['author']} "
                f"({score_note}{status_txt}).{extra}"
            )
            cards = [
                _format_card(b, score=b.get("ai_score") if non_mood_subject else None, badge=None if non_mood_subject else f"RAK-{b['comp']}")
                for b in topic_matches[:3]
            ]
            return _resp(reply, cards)

        # Permintaan rekomendasi umum / mood tanpa topik spesifik -> tampilkan koleksi tersedia secara jujur (tanpa skor palsu!)
        reply = (
            f"{empathy}Dari {len(avail_books)} koleksi yang tersedia saat ini, kamu bisa mencoba "
            f"“{avail_books[0]['title']}” (RAK-{avail_books[0]['comp']}) atau pilih dari daftar di bawah:"
        )
        _set_memory(client_id, last_book_id=avail_books[0]["id"], last_shelf=avail_books[0]["comp"])
        return _resp(reply, [_format_card(b, score=None, badge="Tersedia") for b in avail_books[:3]])

    # --- 9. PENCARIAN BUKU / TOPIK SPESIFIK ATAU INPUT BEBAS ---
    llm_reply = _try_ollama_reply(msg_clean, books, matches, intent)
    if matches:
        _set_memory(client_id, last_book_id=matches[0]["id"], last_shelf=matches[0]["comp"])
        tb = matches[0]
        status_txt = "sedang dipinjam" if tb.get("borrowed") else f"tersedia di RAK-{tb['comp']}"
        if llm_reply:
            return _resp(llm_reply, [_format_card(b, score=b.get("ai_score")) for b in matches[:3]], engine="ollama-local-rag")

        if shelf_codes and shelf_codes[0] != str(tb["comp"]).upper():
            reply = (
                f"Saya menemukan “{tb['title']}” karya {tb['author']}, tetapi lokasinya berada di RAK-{tb['comp']} "
                f"(bukan RAK-{shelf_codes[0]}), status: {status_txt}."
            )
        elif len(matches) == 1:
            reply = (
                f"Saya menemukan 1 buku yang cocok: “{tb['title']}” karya {tb['author']} "
                f"(kategori {tb.get('cat') or 'Umum'}, {status_txt}). "
                + ("" if tb.get("borrowed") else "Klik tombol Lampu untuk menyalakan panduan LED di raknya.")
            )
        else:
            reply = (
                f"Saya menemukan {len(matches)} buku yang cocok. Yang paling relevan adalah "
                f"“{tb['title']}” karya {tb['author']} (kecocokan {tb['ai_score']}%, {status_txt})."
            )
        return _resp(reply, [_format_card(b, score=b.get("ai_score")) for b in matches[:3]])

    # Tidak ada buku cocok sama sekali! Bedakan antara pencarian buku/topik yang belum ada vs obrolan di luar perpustakaan
    if llm_reply:
        return _resp(llm_reply, [], engine="ollama-local-rag")

    if _looks_library_related(msg_clean, intent):
        if shelf_codes and subject:
            reply = (
                f"Maaf, buku atau topik “{subject}” tidak ditemukan di RAK-{shelf_codes[0]} maupun di katalog perpustakaan saat ini. "
                f"Saat ini katalog berisi {len(books)} buku di {_active_shelves_text(books)}."
            )
        elif subject:
            reply = (
                f"Maaf, buku atau topik “{subject}” belum ada di database perpustakaan saat ini. "
                f"Koleksi yang tersedia saat ini adalah: {_catalog_summary_text(books)}."
            )
        else:
            reply = (
                f"Maaf, saya belum menangkap judul buku atau topik yang dicari. "
                f"Kamu bisa tanya mis. “ada buku apa aja?”, “isi rak A1”, atau sebutkan judul buku yang dicari."
            )
        return _resp(reply, [])

    # Pertanyaan/input di luar konteks perpustakaan -> jawab jujur, JANGAN paksa rekomendasi!
    reply = (
        f"Maaf, sebagai asisten khusus perpustakaan LIBRA-TWIN saya belum bisa menjawab “{msg_clean[:70]}”. "
        f"Saya bisa membantu cek daftar buku ({len(books)} koleksi), lokasi & status rak, penulis/sinopsis, "
        f"rekomendasi bacaan, serta menyalakan lampu panduan rak!"
    )
    return _resp(reply, [])


# =============================================================================
# VISION AI: K-MEANS DOMINANT COLOR + COVER SAVE + ML CATEGORY CLASSIFIER
# =============================================================================
def _hex_to_rgb(hex_col: str) -> Tuple[int, int, int]:
    s = (hex_col or "#973311").strip().lstrip("#")
    if len(s) != 6:
        return (151, 51, 17)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (151, 51, 17)


def color_similarity(hex1: str, hex2: str) -> float:
    r1, g1, b1 = _hex_to_rgb(hex1)
    r2, g2, b2 = _hex_to_rgb(hex2)
    dist = math.sqrt((r1 - r2) ** 2 + (g1 - g2) ** 2 + (b1 - b2) ** 2)
    return max(0.0, 1.0 - dist / 441.67)


def extract_dominant_color_kmeans(img: "Image.Image", k: int = 4) -> str:
    """Ekstraksi warna dominan sampul buku menggunakan K-Means Clustering (Pillow + Python)."""
    small = img.convert("RGB").resize((48, 64))
    pixels = list(small.getdata())
    vivid = [
        p for p in pixels
        if not (p[0] > 235 and p[1] > 235 and p[2] > 235)
        and not (p[0] < 20 and p[1] < 20 and p[2] < 20)
    ]
    sample = vivid if len(vivid) >= 40 else pixels

    step = max(1, len(sample) // k)
    centroids = [list(sample[(i * step) % len(sample)]) for i in range(k)]

    for _ in range(6):
        clusters: List[List[Tuple[int, int, int]]] = [[] for _ in range(k)]
        for px in sample:
            best_i = 0
            best_d = 1e9
            for ci, c in enumerate(centroids):
                d = (px[0] - c[0]) ** 2 + (px[1] - c[1]) ** 2 + (px[2] - c[2]) ** 2
                if d < best_d:
                    best_d = d
                    best_i = ci
            clusters[best_i].append(px)
        for ci in range(k):
            if clusters[ci]:
                n = len(clusters[ci])
                centroids[ci] = [
                    sum(p[0] for p in clusters[ci]) / n,
                    sum(p[1] for p in clusters[ci]) / n,
                    sum(p[2] for p in clusters[ci]) / n,
                ]

    def cluster_score(idx: int) -> float:
        c = centroids[idx]
        sat = max(c) - min(c)
        return len(clusters[idx]) * (1.0 + sat / 255.0)

    best_idx = max(range(k), key=cluster_score)
    r, g, b = [int(round(max(0, min(255, v)))) for v in centroids[best_idx]]
    return f"#{r:02x}{g:02x}{b:02x}"


def predict_category(text: str) -> str:
    """Klasifikasi kategori buku otomatis berbasis skor kata kunci & stemming."""
    toks = set(tokenize(text, expand_synonyms=True))
    best_cat = "Umum"
    best_hits = 0
    for cat, kws in CATEGORY_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in toks or kw in (text or "").lower())
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    return best_cat


def parse_ocr_book_fields(ocr_text: str) -> Dict[str, str]:
    """Pisahkan teks OCR sampul menjadi estimasi Judul, Pengarang, Tahun, & Kategori."""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in (ocr_text or "").splitlines()]
    clean_lines = [ln for ln in lines if len(ln) >= 3 and re.search(r"[a-zA-Z]{2,}", ln)]

    year_match = re.search(r"\b(19\d{2}|20[0-3]\d)\b", ocr_text or "")
    year = year_match.group(1) if year_match else str(time.localtime().tm_year)

    title = ""
    author = ""
    if clean_lines:
        title = clean_lines[0][:90]
        if len(clean_lines) >= 2:
            if len(title) < 12 and len(clean_lines) >= 3:
                title = f"{clean_lines[0]} {clean_lines[1]}"[:90]
                author = clean_lines[2][:60]
            else:
                author = clean_lines[-1][:60] if len(clean_lines[-1]) <= 45 else clean_lines[1][:60]

    cat = predict_category(f"{title} {ocr_text}")
    return {
        "title": title,
        "author": author,
        "year": year,
        "cat": cat,
        "synopsis": f"Koleksi {cat} terdeteksi otomatis melalui Scan Sampul AI LIBRA-TWIN." + (f" Judul: {title}." if title else ""),
    }


def analyze_cover_image(
    image_data_url: str,
    ocr_text: str,
    save_dir: Optional[str] = None,
) -> Dict[str, Any]:
    """Proses gambar sampul buku: ekstraksi warna dominan K-Means, simpan thumbnail 3D, & parse OCR."""
    dominant_color = "#973311"
    saved_url = ""

    if HAS_PIL and image_data_url and "," in image_data_url:
        try:
            b64 = image_data_url.split(",", 1)[1]
            raw = base64.b64decode(b64)
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            dominant_color = extract_dominant_color_kmeans(img)

            if save_dir:
                os.makedirs(save_dir, exist_ok=True)
                img.thumbnail((420, 600), Image.LANCZOS)
                fname = f"cover_{int(time.time() * 1000)}.jpg"
                out_path = os.path.join(save_dir, fname)
                img.save(out_path, format="JPEG", quality=84, optimize=True)
                saved_url = f"/covers/{fname}"
        except Exception:
            pass

    parsed = parse_ocr_book_fields(ocr_text)
    return {
        "dominant_color": dominant_color,
        "cover_url": saved_url,
        **parsed,
    }


def vision_find_books(
    image_data_url: str,
    ocr_text: str,
    books: List[Dict[str, Any]],
    top_k: int = 3,
) -> Dict[str, Any]:
    """Snap-to-Find: gabungkan kemiripan teks OCR (TF-IDF) + kemiripan warna dominan K-Means."""
    info = analyze_cover_image(image_data_url, ocr_text, save_dir=None)
    dom_col = info["dominant_color"]

    text_hits = {b["id"]: b["ai_score"] / 100.0 for b in semantic_search_books(ocr_text, books, top_k=len(books))} if (ocr_text or "").strip() else {}

    scored = []
    for b in books:
        t_sim = text_hits.get(b["id"], 0.0)
        c_sim = color_similarity(dom_col, b.get("color", "#973311"))
        combined = (0.75 * t_sim + 0.25 * c_sim) if text_hits else c_sim
        scored.append((combined, b))

    scored.sort(key=lambda x: (-x[0], x[1].get("borrowed", 0)))
    matches = [
        {
            "id": b["id"],
            "title": b["title"],
            "author": b["author"],
            "comp": b["comp"],
            "cat": b.get("cat", ""),
            "borrowed": b.get("borrowed", 0),
            "color": b.get("color", "#973311"),
            "ai_score": int(round(min(99, max(25, sc * 100)))),
        }
        for sc, b in scored[:top_k]
    ]
    return {
        "dominant_color": dom_col,
        "ocr_parsed": info,
        "matches": matches,
    }
