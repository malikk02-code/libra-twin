"""
LIBRA-TWIN v3.5 — Embedded AI/ML Engine (100% Edge-Ready for Raspberry Pi 5)
=============================================================================
Fitur AI/ML yang berjalan ringan & offline langsung di Raspberry Pi 5:
1. Indonesian NLP Semantic Search (TF-IDF + Cosine Similarity + Stemming +
   Lexicon Sinonim/Mood) untuk pencarian makna kalimat bebas & rekomendasi
   buku serupa.
2. Intent, Mood, & Color Extractor ("Jarvis Pustakawan" Voice-to-Light):
   memahami perintah natural (cari/nyalakan lampu/padamkan/warna/mood) dan
   langsung terhubung ke sistem Multi-User + Antrean FIFO + LED WS2812B.
3. Vision Cover Analyzer (K-Means Dominant Color Extraction + Penyimpanan
   Sampul 3D + Klasifikasi Kategori ML) untuk fitur Snap-to-Catalog &
   Snap-to-Find.
4. Optional Local LLM Hook (Ollama Qwen2.5 / Llama3.2) dengan instant fallback
   ke Deterministic RAG Responder (<15 ms) jika Ollama tidak aktif.
"""

import base64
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

# Stopwords umum Bahasa Indonesia & Inggris
STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "pada", "dengan",
    "adalah", "sebagai", "atau", "dalam", "tidak", "ada", "bisa", "juga", "saya",
    "aku", "kamu", "anda", "kita", "kami", "mereka", "nya", "ya", "dong", "nih",
    "sih", "lah", "deh", "tolong", "coba", "mau", "ingin", "lagi", "sedang",
    "buat", "tentang", "soal", "mengenai", "buku", "dong", "banget", "sekali",
    "the", "and", "for", "with", "about", "book", "please", "find", "me", "a",
    "an", "of", "to", "in", "is", "are", "cari", "carikan", "cariin", "libra",
    "halo", "hai", "hello", "hi", "apa", "aja", "saja", "dong", "gak", "nggak",
    "tidak", "punya", "rekomendasi", "rekomendasiin", "rekomendasikan", "kasih",
    "tahu", "tau", "mana", "rak", "lampu", "warna", "nyalain", "nyalakan",
    "hidupkan", "tunjukkan", "tunjukin", "arahkan", "terus", "lalu", "sama",
}

# Ekspansi semantik Bahasa Indonesia (menjembatani bahasa sehari-hari -> metadata buku)
SEMANTIC_SYNONYMS: Dict[str, List[str]] = {
    "stres": ["cemas", "stoik", "stoikisme", "filsafat", "tenang", "emosi", "pengembangan", "diri", "psikologi", "hidup"],
    "cemas": ["stres", "overthinking", "stoik", "filsafat", "tenang", "emosi", "pengembangan", "diri"],
    "overthinking": ["cemas", "stres", "stoik", "filsafat", "emosi", "pengembangan", "diri", "psikologi"],
    "capek": ["tenang", "motivasi", "semangat", "pengembangan", "diri", "hidup", "novel", "ringan"],
    "galau": ["cinta", "novel", "emosi", "psikologi", "filsafat", "kehidupan", "persahabatan"],
    "motivasi": ["semangat", "kebiasaan", "pengembangan", "diri", "sukses", "perjuangan", "hidup", "menghadapi"],
    "semangat": ["motivasi", "perjuangan", "pengembangan", "diri", "harapan", "mimpi"],
    "pengembangan": ["diri", "kebiasaan", "motivasi", "stoik", "hidup", "menghadapi", "mental"],
    "coding": ["algoritma", "pemrograman", "clean", "code", "komputer", "perangkat", "lunak", "teknologi"],
    "program": ["algoritma", "pemrograman", "clean", "code", "komputer", "teknologi"],
    "mikrokontroler": ["mikroprosesor", "embedded", "iot", "hardware", "antarmuka", "elektronika", "teknik", "digital"],
    "arduino": ["mikroprosesor", "embedded", "iot", "sensor", "teknik", "digital"],
    "iot": ["internet", "things", "mqtt", "sensor", "embedded", "mikroprosesor", "teknologi"],
    "jaringan": ["internet", "things", "teknologi", "komunikasi", "data"],
    "novel": ["cerita", "kisah", "sastra", "fiksi", "persahabatan", "cinta", "perjuangan"],
    "cerita": ["novel", "kisah", "menceritakan", "sastra", "sejarah"],
    "sejarah": ["masa", "kolonial", "manusia", "sapiens", "nusantara", "bangsa"],
    "filsafat": ["stoikisme", "pemikiran", "pancasila", "hidup", "cemas"],
    "ekonomi": ["bisnis", "uang", "pasar", "inflasi", "keuangan"],
    "sains": ["fisika", "kimia", "matematika", "kalkulus", "alam"],
    "bangunan": ["arsitektur", "desain", "kayu", "tropis", "nusantara"],
}

# Pemetaan warna lampu dari ucapan / teks natural
COLOR_KEYWORDS: List[Tuple[List[str], str, str]] = [
    (["pelangi", "rainbow", "rgb", "warna-warni", "warna warni", "gerak", "bergerak", "disko", "keren"], "RAINBOW", "RGB Bergerak (Pelangi)"),
    (["biru", "blue", "cyan", "langit", "laut"], "#0EA5E9", "Biru Langit"),
    (["kuning", "yellow", "emas", "gold", "amber", "oren", "oranye", "orange"], "#F59E0B", "Kuning Hangat"),
    (["ungu", "purple", "violet", "lavender"], "#A855F7", "Ungu Lavender"),
    (["pink", "merah muda", "magenta", "rose"], "#EC4899", "Merah Muda"),
    (["hijau", "green", "mint", "emerald"], "#10B981", "Hijau Mint"),
    (["putih", "white", "netral", "terang"], "#FFE8B3", "Putih Hangat"),
]

# Deteksi mood pengunjung -> warna lampu psikologis + sapaan empatik
MOOD_PROFILES: Dict[str, Dict[str, Any]] = {
    "tenang": {
        "triggers": ["stres", "stress", "cemas", "overthinking", "capek", "lelah", "pusing", "penat", "burnout", "sedih", "galau"],
        "color": "#0EA5E9",
        "color_name": "Biru Langit",
        "empathy": "Sepertinya kamu sedang butuh bacaan yang menenangkan pikiran.",
    },
    "semangat": {
        "triggers": ["semangat", "motivasi", "produktif", "sukses", "bangkit", "fokus", "rajin", "juang"],
        "color": "#F59E0B",
        "color_name": "Kuning Hangat",
        "empathy": "Keren! Energi positifmu cocok dengan bacaan yang memicu semangat.",
    },
    "eksplorasi": {
        "triggers": ["bosan", "gabut", "kreatif", "seru", "unik", "penasaran", "kejutan", "random"],
        "color": "RAINBOW",
        "color_name": "RGB Bergerak (Pelangi)",
        "empathy": "Saatnya eksplorasi bacaan seru! Saya pilihkan yang menarik untukmu.",
    },
    "santai": {
        "triggers": ["santai", "ringan", "hiburan", "novel", "sore", "istirahat", "healing"],
        "color": "#10B981",
        "color_name": "Hijau Mint",
        "empathy": "Pas sekali untuk waktu santai—ini rekomendasi bacaan yang nyaman dinikmati.",
    },
}

# Kata kunci kategori untuk klasifikasi otomatis saat Scan Sampul AI
CATEGORY_KEYWORDS: Dict[str, List[str]] = {
    "Teknologi": ["algoritma", "pemrograman", "code", "coding", "python", "java", "web", "data", "iot", "internet", "ai", "komputer", "software", "jaringan"],
    "Teknik": ["mikroprosesor", "mikrokontroler", "embedded", "digital", "elektro", "rangkaian", "robot", "sensor", "sistem", "mesin", "arsitektur"],
    "Pengembangan Diri": ["habit", "kebiasaan", "sukses", "mengerti", "hidup", "menit", "mental", "motivasi", "produktif", "mindset", "leadership", "diri", "berani"],
    "Filsafat": ["filsafat", "filosofi", "stoik", "teras", "logika", "etika", "pemikiran"],
    "Novel": ["novel", "laskar", "bumi", "laut", "luka", "menara", "cinta", "kisah", "pulang", "hujan", "senja", "rindu"],
    "Sejarah": ["sejarah", "sapiens", "nusantara", "perang", "kerajaan", "kolonial", "dunia"],
    "Sains": ["fisika", "kimia", "biologi", "kalkulus", "matematika", "astronomi", "sains"],
    "Ekonomi": ["ekonomi", "bisnis", "investasi", "keuangan", "saham", "manajemen", "marketing"],
    "Psikologi": ["psikologi", "emosi", "jiwa", "perilaku", "sosial", "pikiran"],
}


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
        if st != w and len(st) >= 3:
            tokens.append(st)
        if expand_synonyms:
            for key in (w, st):
                if key in SEMANTIC_SYNONYMS:
                    tokens.extend(SEMANTIC_SYNONYMS[key])
    return tokens


def _book_corpus_text(book: Dict[str, Any]) -> str:
    # Bobot lebih tinggi pada judul & kategori lewat pengulangan terkontrol
    title = book.get("title") or ""
    author = book.get("author") or ""
    cat = book.get("cat") or ""
    pub = book.get("publisher") or ""
    syn = book.get("synopsis") or ""
    p1t = book.get("page1_title") or ""
    p1 = book.get("page1_text") or ""
    comp = f"rak {book.get('comp', '')} {book.get('comp', '')}"
    return f"{title} {title} {author} {author} {cat} {cat} {pub} {syn} {p1t} {p1} {comp}"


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


def semantic_search_books(
    query: str,
    books: List[Dict[str, Any]],
    top_k: int = 4,
    only_available: bool = False,
) -> List[Dict[str, Any]]:
    """Cari buku paling relevan menggunakan TF-IDF + Cosine Similarity + Fuzzy Title Boost."""
    if not books:
        return []

    q_lower = (query or "").strip().lower()
    docs_tokens = [tokenize(_book_corpus_text(b), expand_synonyms=False) for b in books]
    vectors, idf = _build_tfidf(docs_tokens)

    q_tokens = tokenize(q_lower, expand_synonyms=True)
    q_tf = Counter(q_tokens)
    q_total = max(len(q_tokens), 1)
    q_vec = {t: (cnt / q_total) * idf.get(t, 1.4) for t, cnt in q_tf.items()}

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for b, b_vec in zip(books, vectors):
        if only_available and b.get("borrowed"):
            continue
        sim = _cosine_sim(q_vec, b_vec)

        # Bonus kecocokan langsung pada judul / pengarang / kode rak
        title_l = (b.get("title") or "").lower()
        author_l = (b.get("author") or "").lower()
        comp_l = (b.get("comp") or "").lower()
        boost = 0.0
        if title_l and title_l in q_lower:
            boost += 0.75
        elif any(len(w) >= 4 and w in title_l for w in re.findall(r"[a-z0-9]+", q_lower) if w not in STOPWORDS):
            boost += 0.35
        if author_l and any(len(w) >= 4 and w in author_l for w in re.findall(r"[a-z0-9]+", q_lower) if w not in STOPWORDS):
            boost += 0.25
        if comp_l and (f"rak {comp_l}" in q_lower or f"rak-{comp_l}" in q_lower or f" {comp_l}" in f" {q_lower}"):
            boost += 0.20

        # Bonus cakupan kata kunci asli/sinonim yang cocok
        b_tok_set = set(b_vec.keys())
        raw_q_toks = set(tokenize(q_lower, expand_synonyms=False))
        syn_hits = len(set(q_tokens) & b_tok_set)
        cov_boost = 0.0
        if raw_q_toks:
            cov_boost = 0.45 * (len(raw_q_toks & b_tok_set) / len(raw_q_toks))
        if syn_hits > 0:
            cov_boost += min(0.32, syn_hits * 0.11)

        final_score = min(0.99, sim * 1.4 + boost + cov_boost)
        if final_score > 0.06:
            scored.append((final_score, b))

    scored.sort(key=lambda x: (-x[0], x[1].get("borrowed", 0), x[1].get("id", 0)))
    results = []
    for sc, b in scored[:top_k]:
        results.append({
            **b,
            "ai_score": int(round(min(99, max(35, sc * 100)))),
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


def parse_user_intent(message: str) -> Dict[str, Any]:
    """Ekstrak niat (locate/cancel/recommend), warna lampu, dan mood dari kalimat natural."""
    msg = (message or "").strip().lower()

    # 1. Cek perintah batal/matikan lampu
    is_cancel = any(k in msg for k in ["matikan lampu", "padamkan", "batal cari", "batal antre", "matiin lampu", "stop lampu"])

    # 2. Cek perintah aktifkan lampu / tunjukkan rak
    wants_locate = any(k in msg for k in [
        "nyalain", "nyalakan", "hidupkan", "hidupin", "cariin", "carikan",
        "tunjukkan", "tunjukin", "arahkan", "ambil", "fokus", "sorot", "lampu",
    ])

    # 3. Cek warna lampu spesifik
    chosen_color: Optional[str] = None
    chosen_color_name: Optional[str] = None
    for kws, col_val, col_name in COLOR_KEYWORDS:
        if any(kw in msg for kw in kws):
            chosen_color = col_val
            chosen_color_name = col_name
            break

    # 4. Cek mood pengunjung
    detected_mood: Optional[str] = None
    mood_info: Optional[Dict[str, Any]] = None
    for m_key, m_cfg in MOOD_PROFILES.items():
        if any(tr in msg for tr in m_cfg["triggers"]):
            detected_mood = m_key
            mood_info = m_cfg
            if chosen_color is None:
                chosen_color = m_cfg["color"]
                chosen_color_name = m_cfg["color_name"]
            break

    return {
        "action": "cancel" if is_cancel else ("locate" if wants_locate else "recommend"),
        "color": chosen_color,
        "color_name": chosen_color_name,
        "mood": detected_mood,
        "mood_info": mood_info,
    }


def _try_ollama_reply(user_message: str, matches: List[Dict[str, Any]], mood_empathy: str) -> Optional[str]:
    """Hook opsional ke Ollama lokal di Raspberry Pi 5 (jika OLLAMA_MODEL di-set & service aktif)."""
    ollama_url = os.getenv("LIBRA_OLLAMA_URL", "").strip()
    ollama_model = os.getenv("LIBRA_OLLAMA_MODEL", "qwen2.5:1.5b").strip()
    if not ollama_url:
        return None
    ctx = "\n".join(
        f"- {b['title']} oleh {b['author']} (RAK-{b['comp']}, {'Dipinjam' if b['borrowed'] else 'Tersedia'}): {b.get('synopsis', '')[:120]}"
        for b in matches[:3]
    ) or "(Belum ada buku cocok persis)"
    prompt = (
        "Kamu adalah Libra, asisten pustakawan AI ramah di LIBRA-TWIN (Telkom University Surabaya). "
        "Jawab singkat (maksimal 2 kalimat Bahasa Indonesia santai-sopan) berdasarkan data buku berikut:\n"
        f"{ctx}\nPertanyaan pengunjung: {user_message}\nJawaban:"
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
) -> Dict[str, Any]:
    """Otak utama Jarvis Pustakawan AI (NLP + RAG + Action Trigger)."""
    t0 = time.perf_counter()
    intent = parse_user_intent(message)
    matches = semantic_search_books(message, books, top_k=3)

    # Jika tidak ada kecocokan kata tapi user curhat/minta rekomendasi umum -> sarankan buku tersedia
    if not matches and books:
        avail_books = [b for b in books if not b.get("borrowed")] or books
        matches = [{**b, "ai_score": 72} for b in avail_books[:3]]

    mood_info = intent.get("mood_info")
    empathy = (mood_info["empathy"] + " ") if mood_info else ""
    top_book = matches[0] if matches else None

    if intent["action"] == "cancel":
        reply = "Baik, lampu panduan dan antrean pencarian Anda sudah saya padamkan."
        return {
            "reply": reply,
            "intent": intent,
            "matches": [],
            "target_book": None,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "engine": "libra-nlp-rag",
        }

    # Coba Ollama jika diaktifkan, jika tidak langsung pakai RAG responder instan
    llm_reply = _try_ollama_reply(message, matches, empathy)
    if llm_reply:
        reply = llm_reply
        engine = "ollama-local-rag"
    elif not top_book:
        reply = "Maaf, saat ini belum ada buku yang terdaftar di katalog perpustakaan."
        engine = "libra-nlp-rag"
    else:
        status_txt = "sedang dipinjam" if top_book.get("borrowed") else f"tersedia di RAK-{top_book['comp']}"
        col_txt = f" dengan warna {intent['color_name']}" if intent.get("color_name") else ""
        if intent["action"] == "locate" and not top_book.get("borrowed"):
            occ = active_sessions.get(top_book["comp"])
            if occ:
                reply = (
                    f"{empathy}Saya menemukan “{top_book['title']}” karya {top_book['author']} di RAK-{top_book['comp']} "
                    f"(kecocokan {top_book['ai_score']}%). Karena RAK-{top_book['comp']} sedang dipakai pengunjung lain, "
                    f"saya masukkan Anda ke antrean otomatis{col_txt}."
                )
            else:
                reply = (
                    f"{empathy}Saya menemukan “{top_book['title']}” karya {top_book['author']} di RAK-{top_book['comp']} "
                    f"(kecocokan {top_book['ai_score']}%). Lampu RAK-{top_book['comp']} langsung saya nyalakan{col_txt}!"
                )
        else:
            extra = f" Ada juga {len(matches) - 1} pilihan lain di bawah ini." if len(matches) > 1 else ""
            reply = (
                f"{empathy}Saya merekomendasikan “{top_book['title']}” karya {top_book['author']} "
                f"(kecocokan {top_book['ai_score']}%, {status_txt}).{extra} "
                f"Klik tombol Nyalakan Lampu jika ingin langsung diarahkan ke raknya!"
            )
        engine = "libra-nlp-rag"

    return {
        "reply": reply,
        "intent": {
            "action": intent["action"],
            "color": intent["color"],
            "color_name": intent["color_name"],
            "mood": intent["mood"],
        },
        "matches": [
            {
                "id": b["id"],
                "title": b["title"],
                "author": b["author"],
                "comp": b["comp"],
                "cat": b.get("cat", ""),
                "borrowed": b.get("borrowed", 0),
                "color": b.get("color", "#973311"),
                "ai_score": b.get("ai_score", 80),
            }
            for b in matches
        ],
        "target_book": top_book if (intent["action"] == "locate" and top_book and not top_book.get("borrowed")) else None,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        "engine": engine,
    }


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
    # Saring piksel terlalu putih (kertas/latar) atau terlalu hitam agar warna sampul akurat
    vivid = [
        p for p in pixels
        if not (p[0] > 235 and p[1] > 235 and p[2] > 235)
        and not (p[0] < 20 and p[1] < 20 and p[2] < 20)
    ]
    sample = vivid if len(vivid) >= 40 else pixels

    # Inisialisasi centroid deterministik merata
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

    # Pilih cluster terbesar dengan preferensi sedikit lebih tinggi pada warna tersaturasi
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
        # Baris teratas / terpanjang yang bukan penerbit biasanya judul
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
                # Resize proporsional (maks lebar 420px) agar ringan di Pi 5 & tajam di Modal 3D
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
        # Jika ada teks OCR, bobot 75% teks + 25% warna; jika tanpa teks, 100% warna visual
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
