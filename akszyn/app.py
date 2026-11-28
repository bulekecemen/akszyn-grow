#!/usr/bin/env python3
"""Akszyn Store backend - hanya modul standar Python (http.server + sqlite3)."""
import base64
import html as htmllib
import urllib.parse
import csv
import hashlib
import io
import hmac
import json
import mimetypes
import os
import queue
import re
import secrets
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "toko.db"
PBKDF2_ITER = 200_000
SESSION_TTL = 60 * 60 * 12
STATUSES = ["menunggu_pembayaran", "dibayar", "diproses", "selesai", "batal"]
STATIC_ROUTES = {"/": "index.html", "/index.html": "index.html", "/admin": "admin.html", "/admin.html": "admin.html", "/lacak": "lacak.html", "/lacak.html": "lacak.html"}
_db_lock = threading.Lock()
_login_attempts = {}
_order_attempts = {}
_promo_attempts = {}
_review_attempts = {}
_proof_attempts = {}
_track_attempts = {}
_pay_attempts = {}
_pay_status_attempts = {}
UNPAID_TTL = 60 * 60 * 24

DEFAULT_PRODUCTS = [
    ("Followers Instagram", "instagram", "followers", "Followers aktif bertahap, aman untuk akun bisnis & personal.", 15000, 1000, "followers", 100, 50000, 100, 1000000),
    ("Likes Instagram", "instagram", "likes", "Likes instan untuk postingan & reels, proses mulai 5 menit.", 8000, 1000, "likes", 100, 50000, 100, 1000000),
    ("Views YouTube", "youtube", "views", "Views berkualitas retensi tinggi untuk video YouTube.", 20000, 1000, "views", 500, 100000, 500, 1000000),
    ("Followers TikTok", "tiktok", "followers", "Followers TikTok real-look, garansi isi ulang 30 hari.", 18000, 1000, "followers", 100, 50000, 100, 1000000),
    ("Akun Siap Pakai Instagram", "instagram", "account", "Akun IG umur 1+ tahun, sudah ada followers & postingan.", 75000, 1, "akun", 1, 20, 1, 25),
    ("Akun Premium", "premium", "premium", "Akun premium streaming & produktivitas, garansi selama masa aktif.", 35000, 1, "akun", 1, 10, 1, 40),
]
DEFAULT_SETTINGS = {
    "wa_number": "6281234567890",
    "payments": json.dumps([
        {"id": "qris", "name": "QRIS", "account": "Semua e-wallet & m-banking", "holder": "Akszyn Store"},
        {"id": "dana", "name": "DANA", "account": "081234567890", "holder": "Akszyn Store"},
        {"id": "ovo", "name": "OVO", "account": "081234567890", "holder": "Akszyn Store"},
        {"id": "gopay", "name": "GoPay", "account": "081234567890", "holder": "Akszyn Store"},
        {"id": "bca", "name": "Bank BCA", "account": "1234567890", "holder": "Akszyn Store"},
        {"id": "bri", "name": "Bank BRI", "account": "0123456789012", "holder": "Akszyn Store"},
    ]),
    "qris_image": "",
    "testimonials": json.dumps([
        {"name": "Rina A.", "role": "Pemilik online shop", "rating": 5,
         "text": "Followers masuk bertahap, akun olshop saya jadi lebih dipercaya pembeli. Adminnya fast respon banget."},
        {"name": "Dimas P.", "role": "Content creator", "rating": 5,
         "text": "Views YouTube naik dan stabil, nggak drop. Harga paling masuk akal dibanding tempat lain."},
        {"name": "Sari N.", "role": "Social media agency", "rating": 5,
         "text": "Beli akun siap pakai buat campaign klien, langsung dikirim lengkap dengan datanya. Recommended."},
    ]),
    "faqs": json.dumps([
        {"q": "Apakah layanan ini aman untuk akun saya?", "a": "Aman. Kami tidak pernah meminta password akun untuk layanan followers, likes, dan views — cukup username atau link postingan."},
        {"q": "Berapa lama pesanan diproses?", "a": "Umumnya mulai 5–30 menit setelah pembayaran dikonfirmasi, dan selesai bertahap dalam 1–24 jam tergantung jumlah."},
        {"q": "Bagaimana jika followers berkurang?", "a": "Layanan bergaransi isi ulang selama 30 hari. Hubungi CS dengan nomor transaksi untuk klaim garansi."},
        {"q": "Metode pembayaran apa saja yang tersedia?", "a": "QRIS, DANA, OVO, GoPay, dan transfer bank. Detail nomor tujuan muncul setelah pesanan dibuat."},
    ]),
}
UPLOAD_DIR = DATA_DIR / "uploads"
MAX_BODY = 4 * 1024 * 1024
MAX_JSON_BODY = 64 * 1024
QRIS_MAX = 2 * 1024 * 1024
PROOF_DIR = DATA_DIR / "uploads" / "bukti"
PROOF_RE = re.compile(r"^/api/admin/proof/(\d+)$")
ASSET_RE = re.compile(r"/assets/[A-Za-z0-9_-]+\.(?:svg|png|jpg|jpeg|webp|ico)")
TESTI_DIR = DATA_DIR / "uploads" / "testimoni"
TESTI_URL_RE = re.compile(r"/api/testi-image/([a-f0-9]{16}\.(?:png|jpg|webp))")
IMAGE_TYPES = {b"\x89PNG\r\n\x1a\n": ("png", "image/png"), b"\xff\xd8\xff": ("jpg", "image/jpeg"), b"RIFF": ("webp", "image/webp")}


def prune(store, window=900):
    if len(store) > 500:
        for k in [k for k, v in store.items() if not v or time.time() - v[-1] > window]:
            store.pop(k, None)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), PBKDF2_ITER).hex()
    return salt, digest


def init_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with _db_lock, db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS products(
            id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, platform TEXT, kind TEXT,
            description TEXT, price INTEGER NOT NULL, price_per INTEGER NOT NULL DEFAULT 1, unit TEXT,
            min_qty INTEGER NOT NULL DEFAULT 1, max_qty INTEGER NOT NULL DEFAULT 1, step INTEGER NOT NULL DEFAULT 1,
            stock INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1, created_at TEXT);
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE, product_id INTEGER, product_name TEXT,
            qty INTEGER, unit TEXT, total INTEGER, buyer_name TEXT, whatsapp TEXT, target TEXT, note TEXT,
            payment_method TEXT, status TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE IF NOT EXISTS admins(username TEXT PRIMARY KEY, salt TEXT, hash TEXT);
        CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, username TEXT, expires INTEGER);
        CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE IF NOT EXISTS promos(
            id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT UNIQUE NOT NULL, description TEXT, type TEXT NOT NULL,
            value INTEGER NOT NULL, min_total INTEGER NOT NULL DEFAULT 0, max_discount INTEGER NOT NULL DEFAULT 0,
            quota INTEGER NOT NULL DEFAULT 0, used INTEGER NOT NULL DEFAULT 0, expires TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1, created_at TEXT);
        CREATE TABLE IF NOT EXISTS reviews(
            id INTEGER PRIMARY KEY AUTOINCREMENT, order_id INTEGER UNIQUE, order_code TEXT, name TEXT, product_name TEXT,
            rating INTEGER, text TEXT, image TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending', created_at TEXT);
        """)
        prcols = {r["name"] for r in c.execute("PRAGMA table_info(products)")}
        for col, ddl in (("smm_service_id", "TEXT NOT NULL DEFAULT ''"), ("smm_type", "TEXT NOT NULL DEFAULT 'quantity'"),
                         ("smm_cost", "INTEGER NOT NULL DEFAULT 0"), ("category", "TEXT NOT NULL DEFAULT ''"),
                         ("smm_auto", "INTEGER NOT NULL DEFAULT 0"), ("speed", "TEXT NOT NULL DEFAULT ''"),
                         ("speed_min", "INTEGER NOT NULL DEFAULT 0"), ("refill", "INTEGER NOT NULL DEFAULT 0")):
            if col not in prcols:
                c.execute(f"ALTER TABLE products ADD COLUMN {col} {ddl}")
        ocols = {r["name"] for r in c.execute("PRAGMA table_info(orders)")}
        for col, ddl in (("comments", "TEXT NOT NULL DEFAULT ''"), ("smm_order_id", "TEXT NOT NULL DEFAULT ''"),
                         ("smm_status", "TEXT NOT NULL DEFAULT ''"), ("smm_error", "TEXT NOT NULL DEFAULT ''"),
                         ("smm_start_count", "TEXT NOT NULL DEFAULT ''"), ("smm_remains", "TEXT NOT NULL DEFAULT ''"),
                         ("smm_checked_at", "TEXT NOT NULL DEFAULT ''"), ("cost", "INTEGER NOT NULL DEFAULT 0"),
                         ("pay_token", "TEXT NOT NULL DEFAULT ''"), ("pay_url", "TEXT NOT NULL DEFAULT ''"),
                         ("pay_status", "TEXT NOT NULL DEFAULT ''"), ("pay_type", "TEXT NOT NULL DEFAULT ''"),
                         ("paid_at", "TEXT NOT NULL DEFAULT ''")):
            if col not in ocols:
                c.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
                if col == "cost":
                    c.execute("UPDATE orders SET cost=(SELECT (p.smm_cost*orders.qty+500)/1000 FROM products p WHERE p.id=orders.product_id"
                              " AND p.smm_cost>0) WHERE EXISTS(SELECT 1 FROM products p WHERE p.id=orders.product_id AND p.smm_cost>0)")
        for k, v in (("smm_api_key", ""), ("smm_secret_key", ""), ("smm_markup", "30"), ("smm_auto_forward", "1"),
                     ("smm_auto_status", "1"), ("smm_interval", "120"),
                     ("smm_balance_min", "50000"), ("smm_balance", ""), ("smm_balance_at", ""),
                     ("smm_catalog_auto", "1"), ("smm_markup_platform", "{}"), ("smm_catalog_hours", "6"), ("smm_catalog_at", ""), ("smm_catalog_result", "")):
            c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (k, v))
        pcols = {r["name"] for r in c.execute("PRAGMA table_info(promos)")}
        if "public" not in pcols:
            c.execute("ALTER TABLE promos ADD COLUMN public INTEGER NOT NULL DEFAULT 1")
        cols = {r["name"] for r in c.execute("PRAGMA table_info(orders)")}
        for col, ddl in (("subtotal", "INTEGER"), ("discount", "INTEGER NOT NULL DEFAULT 0"), ("promo_code", "TEXT NOT NULL DEFAULT ''"),
                         ("proof_image", "TEXT NOT NULL DEFAULT ''"), ("proof_at", "TEXT NOT NULL DEFAULT ''")):
            if col not in cols:
                c.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
        c.execute("UPDATE orders SET subtotal=total WHERE subtotal IS NULL")
        if c.execute("SELECT COUNT(*) FROM promos").fetchone()[0] == 0:
            c.execute("INSERT INTO promos(code,description,type,value,min_total,max_discount,quota,expires,active,created_at)"
                      " VALUES(?,?,?,?,?,?,?,?,1,?)", ("HEMAT10", "Contoh: diskon 10% min. belanja Rp20.000", "percent", 10, 20000, 25000, 0, "", now_iso()))
        if c.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0:
            c.executemany(
                "INSERT INTO products(name,platform,kind,description,price,price_per,unit,min_qty,max_qty,step,stock,active,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,1,?)",
                [p + (now_iso(),) for p in DEFAULT_PRODUCTS])
        if c.execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 0:
            salt, digest = hash_password("admin123")
            c.execute("INSERT INTO admins VALUES(?,?,?)", ("admin", salt, digest))
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)", (k, v))


def get_settings(c):
    s = {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings")}
    return {"wa_number": s.get("wa_number", ""), "payments": json.loads(s.get("payments", "[]")),
            "qris_image": s.get("qris_image", "")}


def get_content(c):
    s = {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings WHERE key IN ('testimonials','faqs','gallery')")}
    return {"testimonials": json.loads(s.get("testimonials", "[]")), "faqs": json.loads(s.get("faqs", "[]")),
            "gallery": json.loads(s.get("gallery", "[]"))}


def set_setting(c, key, value):
    c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def product_dict(r):
    return {k: r[k] for k in r.keys()} | {"active": bool(r["active"])}


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


def calc_total(price, price_per, qty):
    return (price * qty + price_per // 2) // price_per


def require_str(body, key, lo, hi, label):
    v = body.get(key, "")
    if not isinstance(v, str):
        raise ApiError(400, f"{label} tidak valid")
    v = v.strip()
    if not (lo <= len(v) <= hi):
        raise ApiError(400, f"{label} wajib {lo}-{hi} karakter")
    return v


def require_int(body, key, lo, hi, label):
    v = body.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float, str)):
        raise ApiError(400, f"{label} tidak valid")
    try:
        v = int(str(v).strip())
    except ValueError:
        raise ApiError(400, f"{label} harus angka")
    if not (lo <= v <= hi):
        raise ApiError(400, f"{label} harus antara {lo} dan {hi}")
    return v


def normalize_wa(raw):
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    if not re.fullmatch(r"62\d{8,13}", digits):
        raise ApiError(400, "Nomor WhatsApp tidak valid (contoh 081234567890)")
    return digits


# ---------- handlers ----------

HIDDEN_PRODUCT_FIELDS = ("smm_service_id", "smm_cost", "created_at")


def public_product(r):
    return {k: v for k, v in product_dict(r).items() if k not in HIDDEN_PRODUCT_FIELDS}


def h_products(c, req):
    expire_unpaid(c)
    rows = c.execute("SELECT * FROM products WHERE active=1 AND smm_auto=0 ORDER BY id").fetchall()
    return [public_product(r) for r in rows]


def h_catalog(c, req):
    plats = [{"k": r["platform"], "n": r["n"]} for r in c.execute(
        "SELECT platform, COUNT(*) n FROM products WHERE active=1 GROUP BY platform ORDER BY n DESC")]
    cats = [{"name": r["category"] or "Lainnya", "platform": r["platform"], "n": r["n"], "min_price": r["mp"]} for r in c.execute(
        "SELECT category, platform, COUNT(*) n, MIN(price) mp FROM products WHERE active=1 GROUP BY category, platform ORDER BY platform, category")]
    return {"total": sum(p["n"] for p in plats), "platforms": plats, "categories": cats}


def h_catalog_items(c, req):
    q = req["query"]
    where, args = ["active=1"], []
    if q.get("platform"):
        where.append("platform=?"); args.append(q["platform"][:30])
    if q.get("category"):
        where.append("(CASE WHEN category='' THEN 'Lainnya' ELSE category END)=?"); args.append(q["category"][:120])
    for w in (q.get("q") or "").lower().split()[:5]:
        where.append("lower(name || ' ' || category) LIKE ?"); args.append(f"%{w[:40]}%")
    try:
        limit, offset = min(max(int(q.get("limit", 24)), 1), 200), max(int(q.get("offset", 0)), 0)
    except ValueError:
        raise ApiError(400, "Parameter limit/offset harus angka")
    sql = " WHERE " + " AND ".join(where)
    total = c.execute("SELECT COUNT(*) FROM products" + sql, args).fetchone()[0]
    order = {"murah": "price, id", "mahal": "price DESC, id", "cepat": "CASE WHEN speed_min>0 THEN 0 ELSE 1 END, speed_min, price, id"}.get(
        q.get("sort"), "smm_auto, category, price, id")
    rows = c.execute("SELECT * FROM products" + sql + " ORDER BY " + order + " LIMIT ? OFFSET ?", args + [limit, offset]).fetchall()
    return {"total": total, "items": [public_product(r) for r in rows]}


def mt_keys():
    sk, ck = os.environ.get("MIDTRANS_SERVER_KEY") or "", os.environ.get("MIDTRANS_CLIENT_KEY") or ""
    return sk, ck, not sk.startswith("SB-")


def mt_keys_valid():
    sk, ck, _ = mt_keys()
    return sk.startswith(("Mid-server-", "SB-Mid-server-")) and ck.startswith(("Mid-client-", "SB-Mid-client-"))


def gateway_on():
    return mt_keys_valid()


AUTO_PAY = {"id": "otomatis", "name": "Bayar Otomatis", "account": "QRIS · GoPay · ShopeePay · DANA · Virtual Account", "holder": "Midtrans"}


def h_settings(c, req):
    s = get_settings(c)
    sk, ck, prod = mt_keys()
    s["gateway"] = {"enabled": gateway_on(), "client_key": ck if gateway_on() else "",
                    "snap_js": ("https://app.midtrans.com" if prod else "https://app.sandbox.midtrans.com") + "/snap/snap.js"}
    if gateway_on():
        s["payments"] = [AUTO_PAY]
    return s


def h_public_stats(c, req):
    products = c.execute("SELECT COUNT(*) FROM products WHERE active=1").fetchone()[0]
    customers = c.execute("SELECT COUNT(DISTINCT whatsapp) FROM orders").fetchone()[0]
    done = c.execute("SELECT COUNT(*) FROM orders WHERE status='selesai'").fetchone()[0]
    # Angka dasar contoh agar katalog tidak tampak kosong; ganti sesuai data nyata.
    return {"products": products, "customers": 2400 + customers, "completed": 8700 + done}


def expire_unpaid(c):
    cutoff = datetime.fromtimestamp(time.time() - UNPAID_TTL, timezone.utc).isoformat(timespec="seconds")
    for o in c.execute("SELECT id,qty,product_id,promo_code FROM orders WHERE status='menunggu_pembayaran' AND proof_image='' AND created_at<?", (cutoff,)).fetchall():
        c.execute("UPDATE products SET stock=stock+? WHERE id=?", (o["qty"], o["product_id"]))
        if o["promo_code"]:
            c.execute("UPDATE promos SET used=MAX(used-1,0) WHERE code=?", (o["promo_code"],))
        c.execute("UPDATE orders SET status='batal', updated_at=? WHERE id=?", (now_iso(), o["id"]))


def h_order(c, req):
    ip = req["ip"]
    recent = [t for t in _order_attempts.get(ip, []) if time.time() - t < 600]
    if len(recent) >= 10:
        raise ApiError(429, "Terlalu banyak pesanan dari perangkat ini, coba lagi nanti")
    prune(_order_attempts)
    _order_attempts[ip] = recent + [time.time()]
    expire_unpaid(c)
    b = req["json"]
    pid = require_int(b, "product_id", 1, 10**9, "Produk")
    p = c.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
    if not p:
        raise ApiError(400, "Produk tidak ditemukan atau nonaktif")
    qty = require_int(b, "qty", p["min_qty"], p["max_qty"], "Kuantitas")
    if p["step"] > 1 and qty % p["step"]:
        raise ApiError(400, f"Kuantitas harus kelipatan {p['step']}")
    if qty > p["stock"]:
        raise ApiError(400, "Stok tidak mencukupi")
    comments = ""
    if p["smm_type"] == "komen":
        raw = b.get("comments")
        lines = [ln.strip() for ln in (raw if isinstance(raw, str) else "").splitlines() if ln.strip()]
        if len(lines) != qty or any(len(ln) > 300 for ln in lines):
            raise ApiError(400, f"Isi tepat {qty} komentar (satu per baris, maks 300 karakter per komentar)")
        comments = "\n".join(lines)
    name = require_str(b, "buyer_name", 2, 60, "Nama")
    wa = normalize_wa(b.get("whatsapp") if isinstance(b.get("whatsapp"), str) else "")
    target = require_str(b, "target", 1, 150, "Tujuan akun")
    note = b.get("note") or ""
    if not isinstance(note, str) or len(note) > 300:
        raise ApiError(400, "Catatan maksimal 300 karakter")
    settings = get_settings(c)
    methods = {"otomatis": AUTO_PAY} if gateway_on() else {m["id"]: m for m in settings["payments"]}
    pm = b.get("payment_method") or ""
    if pm not in methods:
        raise ApiError(400, "Metode pembayaran tidak valid")
    subtotal = calc_total(p["price"], p["price_per"], qty)
    promo_code, discount = "", 0
    if b.get("promo_code"):
        promo, discount = apply_promo(c, b.get("promo_code"), subtotal)
        promo_code = promo["code"]
        c.execute("UPDATE promos SET used=used+1 WHERE id=?", (promo["id"],))
    total = subtotal - discount
    code = "AKZ-" + datetime.now(timezone.utc).strftime("%y%m%d") + "-" + secrets.token_hex(3).upper()
    ts = now_iso()
    c.execute("UPDATE products SET stock=stock-? WHERE id=?", (qty, pid))
    c.execute(
        "INSERT INTO orders(code,product_id,product_name,qty,unit,subtotal,discount,promo_code,total,buyer_name,whatsapp,target,note,"
        "payment_method,status,created_at,updated_at,comments,cost) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, pid, p["name"], qty, p["unit"], subtotal, discount, promo_code, total, name, wa, target, note.strip(), pm,
         "menunggu_pembayaran", ts, ts, comments, calc_total(p["smm_cost"], 1000, qty) if p["smm_cost"] else 0))
    return {"ok": True, "code": code, "total": total, "subtotal": subtotal, "discount": discount, "promo_code": promo_code,
            "status": "menunggu_pembayaran", "product_name": p["name"],
            "qty": qty, "unit": p["unit"], "payment": methods[pm], "wa_number": settings["wa_number"], "created_at": ts,
            "auto_pay": pm == "otomatis"}


def h_login(c, req):
    ip = req["ip"]
    attempts = [t for t in _login_attempts.get(ip, []) if time.time() - t < 300]
    if len(attempts) >= 8:
        raise ApiError(429, "Terlalu banyak percobaan, coba lagi 5 menit lagi")
    b = req["json"]
    user = str(b.get("username", "")).strip()
    pwd = str(b.get("password", ""))
    row = c.execute("SELECT * FROM admins WHERE username=?", (user,)).fetchone()
    if not row or not hmac.compare_digest(hash_password(pwd, row["salt"])[1], row["hash"]):
        prune(_login_attempts)
        _login_attempts[ip] = attempts + [time.time()]
        raise ApiError(401, "Username atau password salah")
    _login_attempts.pop(ip, None)
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM sessions WHERE expires<?", (int(time.time()),))
    c.execute("INSERT INTO sessions VALUES(?,?,?)", (hashlib.sha256(token.encode()).hexdigest(), user, int(time.time()) + SESSION_TTL))
    req["set_cookie"] = session_cookie(token, SESSION_TTL, req["secure"])
    return {"ok": True, "username": user, "default_password": pwd == "admin123"}


def session_cookie(token, max_age, secure):
    return f"akz_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age={max_age}" + ("; Secure" if secure else "")


def h_logout(c, req):
    if req["token"]:
        c.execute("DELETE FROM sessions WHERE token_hash=?", (hashlib.sha256(req["token"].encode()).hexdigest(),))
    req["set_cookie"] = session_cookie("", 0, req["secure"])
    return {"ok": True}


def current_user(c, req):
    if not req["token"]:
        return None
    row = c.execute("SELECT username FROM sessions WHERE token_hash=? AND expires>?",
                    (hashlib.sha256(req["token"].encode()).hexdigest(), int(time.time()))).fetchone()
    return row["username"] if row else None


def h_me(c, req):
    user = current_user(c, req)
    if not user:
        raise ApiError(401, "Belum login")
    row = c.execute("SELECT salt,hash FROM admins WHERE username=?", (user,)).fetchone()
    return {"username": user, "default_password": hmac.compare_digest(hash_password("admin123", row["salt"])[1], row["hash"])}


def promo_dict(r):
    return {k: r[k] for k in r.keys()} | {"active": bool(r["active"]), "public": bool(r["public"])}


def apply_promo(c, raw_code, subtotal):
    code = str(raw_code or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,20}", code):
        raise ApiError(400, "Kode promo tidak valid")
    p = c.execute("SELECT * FROM promos WHERE code=? AND active=1", (code,)).fetchone()
    if not p:
        raise ApiError(400, "Kode promo tidak ditemukan atau sudah tidak aktif")
    if p["expires"] and datetime.now(WIB).strftime("%Y-%m-%d") > p["expires"]:
        raise ApiError(400, "Kode promo sudah kedaluwarsa")
    if p["quota"] and p["used"] >= p["quota"]:
        raise ApiError(400, "Kuota kode promo sudah habis")
    if subtotal < p["min_total"]:
        raise ApiError(400, f"Minimal belanja Rp{p['min_total']:,} untuk kode ini".replace(",", "."))
    disc = subtotal * p["value"] // 100 if p["type"] == "percent" else p["value"]
    if p["max_discount"]:
        disc = min(disc, p["max_discount"])
    return p, max(0, min(disc, subtotal))


def h_promo_check(c, req):
    ip = req["ip"]
    recent = [t for t in _promo_attempts.get(ip, []) if time.time() - t < 60]
    if len(recent) >= 20:
        raise ApiError(429, "Terlalu banyak percobaan kode promo, tunggu sebentar")
    prune(_promo_attempts)
    _promo_attempts[ip] = recent + [time.time()]
    b = req["json"]
    pid = require_int(b, "product_id", 1, 10**9, "Produk")
    p = c.execute("SELECT * FROM products WHERE id=? AND active=1", (pid,)).fetchone()
    if not p:
        raise ApiError(400, "Produk tidak ditemukan")
    qty = require_int(b, "qty", p["min_qty"], p["max_qty"], "Kuantitas")
    subtotal = calc_total(p["price"], p["price_per"], qty)
    promo, disc = apply_promo(c, b.get("code"), subtotal)
    label = f"Diskon {promo['value']}%" if promo["type"] == "percent" else f"Potongan Rp{promo['value']:,}".replace(",", ".")
    return {"code": promo["code"], "label": label, "description": promo["description"], "subtotal": subtotal,
            "discount": disc, "total": subtotal - disc}


def h_admin_promos(c, req):
    return [promo_dict(r) for r in c.execute("SELECT * FROM promos ORDER BY active DESC, id DESC")]


def h_admin_promo_save(c, req):
    b = req["json"]
    code = str(b.get("code", "")).strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,20}", code):
        raise ApiError(400, "Kode promo 3-20 karakter: huruf, angka, - atau _")
    ptype = b.get("type")
    if ptype not in ("percent", "fixed"):
        raise ApiError(400, "Jenis diskon tidak valid")
    value = require_int(b, "value", 1, 100 if ptype == "percent" else 10**9, "Nilai diskon")
    expires = str(b.get("expires") or "").strip()
    if expires and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expires):
        raise ApiError(400, "Tanggal berakhir harus YYYY-MM-DD")
    fields = {"code": code, "description": str(b.get("description") or "").strip()[:120], "type": ptype, "value": value,
              "min_total": require_int(b, "min_total", 0, 10**10, "Minimal belanja"),
              "max_discount": require_int(b, "max_discount", 0, 10**10, "Maksimal potongan"),
              "quota": require_int(b, "quota", 0, 10**7, "Kuota"), "expires": expires,
              "active": 0 if b.get("active") is False else 1, "public": 0 if b.get("public") in (False, 0, "0") else 1}
    dup = c.execute("SELECT id FROM promos WHERE code=?", (code,)).fetchone()
    pid = b.get("id")
    if pid:
        pid = require_int(b, "id", 1, 10**9, "ID promo")
        if not c.execute("SELECT 1 FROM promos WHERE id=?", (pid,)).fetchone():
            raise ApiError(404, "Promo tidak ditemukan")
        if dup and dup["id"] != pid:
            raise ApiError(400, "Kode promo sudah dipakai")
        c.execute(f"UPDATE promos SET {','.join(k + '=?' for k in fields)} WHERE id=?", (*fields.values(), pid))
    else:
        if dup:
            raise ApiError(400, "Kode promo sudah dipakai")
        pid = c.execute(f"INSERT INTO promos({','.join(fields)},created_at) VALUES({','.join('?' * (len(fields) + 1))})",
                        (*fields.values(), now_iso())).lastrowid
    return promo_dict(c.execute("SELECT * FROM promos WHERE id=?", (pid,)).fetchone())


def h_admin_promo_delete(c, req):
    pid = require_int(req["json"], "id", 1, 10**9, "ID promo")
    if not c.execute("DELETE FROM promos WHERE id=?", (pid,)).rowcount:
        raise ApiError(404, "Promo tidak ditemukan")
    return {"ok": True, "id": pid}


def h_admin_notify(c, req):
    try:
        after = int(req["query"].get("after", 0))
    except ValueError:
        raise ApiError(400, "Parameter after harus angka")
    latest = c.execute("SELECT COALESCE(MAX(id),0) FROM orders").fetchone()[0]
    rows = [] if req["query"].get("init") else c.execute(
        "SELECT id,code,buyer_name,product_name,qty,unit,total,created_at FROM orders WHERE id>? ORDER BY id DESC LIMIT 20", (after,)).fetchall()
    since = str(req["query"].get("since", ""))
    proofs = [] if req["query"].get("init") or not since else c.execute(
        "SELECT id,code,buyer_name,product_name,total,proof_at FROM orders WHERE proof_at>=? ORDER BY proof_at DESC LIMIT 20", (since,)).fetchall()
    return {"latest_id": latest, "new": [{k: r[k] for k in r.keys()} for r in rows],
            "proofs": [{k: r[k] for k in r.keys()} for r in proofs], "server_time": now_iso()}


def h_order_proof(c, req):
    ip = req["ip"]
    recent = [t for t in _proof_attempts.get(ip, []) if time.time() - t < 600]
    if len(recent) >= 10:
        raise ApiError(429, "Terlalu banyak percobaan, coba lagi nanti")
    prune(_proof_attempts)
    _proof_attempts[ip] = recent + [time.time()]
    expire_unpaid(c)
    b = req["json"]
    code = str(b.get("code", "")).strip().upper()
    wa = normalize_wa(str(b.get("whatsapp", "")))
    o = c.execute("SELECT * FROM orders WHERE code=? AND whatsapp=?", (code, wa)).fetchone()
    if not o:
        raise ApiError(400, "Nomor transaksi dan WhatsApp tidak cocok dengan pesanan mana pun")
    if o["status"] != "menunggu_pembayaran":
        raise ApiError(400, "Pesanan ini tidak sedang menunggu pembayaran")
    data, kind = decode_image(b.get("image"))
    PROOF_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{o['id']}-{secrets.token_hex(6)}.{kind[0]}"
    (PROOF_DIR / name).write_bytes(data)
    if o["proof_image"] and (PROOF_DIR / o["proof_image"]).is_file():
        (PROOF_DIR / o["proof_image"]).unlink()
    ts = now_iso()
    c.execute("UPDATE orders SET proof_image=?, proof_at=?, updated_at=? WHERE id=?", (name, ts, ts, o["id"]))
    return {"ok": True, "code": o["code"], "proof_at": ts}


def h_admin_proof(c, req, oid):
    o = c.execute("SELECT proof_image FROM orders WHERE id=?", (oid,)).fetchone()
    f = PROOF_DIR / o["proof_image"] if o and o["proof_image"] else None
    if not f or not f.is_file():
        raise ApiError(404, "Bukti transfer belum diunggah")
    ctype = next(t for e, t in IMAGE_TYPES.values() if e == f.suffix[1:])
    return RawResponse(f.read_bytes(), ctype)


def h_admin_top_products(c, req):
    try:
        days = min(max(int(req["query"].get("days", 30)), 0), 3650)
    except ValueError:
        raise ApiError(400, "Parameter days harus angka")
    sql = ("SELECT o.product_id, MAX(o.product_name) AS name, MAX(o.unit) AS unit, COUNT(*) AS orders, SUM(o.qty) AS qty,"
           " SUM(o.total) AS revenue, p.platform, p.kind, p.active FROM orders o LEFT JOIN products p ON p.id=o.product_id"
           " WHERE o.status IN ('dibayar','diproses','selesai')")
    args = []
    if days:
        sql += " AND o.created_at>=?"
        args.append(datetime.fromtimestamp(time.time() - days * 86400, timezone.utc).isoformat(timespec="seconds"))
    total_sql = "SELECT COALESCE(SUM(total),0) FROM orders o" + sql[sql.index(" WHERE"):]
    total = c.execute(total_sql, args).fetchone()[0] or 1
    sql += " GROUP BY o.product_id ORDER BY revenue DESC, orders DESC LIMIT 10"
    rows = [{k: r[k] for k in r.keys()} for r in c.execute(sql, args)]
    for r in rows:
        r["share"] = round(r["revenue"] * 100 / total, 1)
        r["active"] = bool(r["active"])
    return rows


def h_admin_stats(c, req):
    q = lambda sql: c.execute(sql).fetchone()[0]
    return {
        "total_orders": q("SELECT COUNT(*) FROM orders"),
        "revenue": q("SELECT COALESCE(SUM(total),0) FROM orders WHERE status IN ('dibayar','diproses','selesai')"),
        "active_products": q("SELECT COUNT(*) FROM products WHERE active=1"),
        "pending_orders": q("SELECT COUNT(*) FROM orders WHERE status='menunggu_pembayaran'"),
    }


def h_admin_orders(c, req):
    expire_unpaid(c)
    rows = c.execute("SELECT o.*, COALESCE(p.smm_service_id,'')<>'' AS smm_linked FROM orders o LEFT JOIN products p ON p.id=o.product_id"
                     " ORDER BY o.id DESC LIMIT 500").fetchall()
    return [{k: r[k] for k in r.keys() if k not in ("pay_token",)} | {"smm_linked": bool(r["smm_linked"])} for r in rows]


def h_admin_order_status(c, req):
    b = req["json"]
    oid = require_int(b, "id", 1, 10**12, "ID pesanan")
    status = b.get("status")
    if status not in STATUSES:
        raise ApiError(400, "Status tidak valid")
    o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        raise ApiError(404, "Pesanan tidak ditemukan")
    apply_status(c, o, status)
    forward = status == "dibayar" and smm_should_forward(c, o)
    if forward:
        SMM_QUEUE.put(oid)
    return {"ok": True, "id": oid, "status": status, "smm_queued": forward}


def apply_status(c, o, status):
    oid = o["id"]
    if o["promo_code"] and o["status"] == "batal" and status != "batal":
        pr = c.execute("SELECT quota,used FROM promos WHERE code=?", (o["promo_code"],)).fetchone()
        if pr and pr["quota"] and pr["used"] >= pr["quota"]:
            raise ApiError(400, f"Kuota kode promo {o['promo_code']} sudah habis, pesanan tidak bisa diaktifkan lagi")
    if o["promo_code"] and (status == "batal") != (o["status"] == "batal"):
        c.execute("UPDATE promos SET used=MAX(used+?,0) WHERE code=?", (-1 if status == "batal" else 1, o["promo_code"]))
    if status == "batal" and o["status"] != "batal":
        c.execute("UPDATE products SET stock=stock+? WHERE id=?", (o["qty"], o["product_id"]))
    elif o["status"] == "batal" and status != "batal":
        c.execute("UPDATE products SET stock=MAX(stock-?,0) WHERE id=?", (o["qty"], o["product_id"]))
    c.execute("UPDATE orders SET status=?, updated_at=? WHERE id=?", (status, now_iso(), oid))


def h_admin_products(c, req):
    kw = (req["query"].get("q") or "").lower().split()[:5]
    if kw:
        rows = c.execute("SELECT * FROM products WHERE " + " AND ".join(["lower(name || ' ' || category || ' ' || smm_service_id) LIKE ?"] * len(kw)) +
                         " ORDER BY active DESC, id LIMIT 100", [f"%{w[:40]}%" for w in kw]).fetchall()
    else:
        rows = c.execute("SELECT * FROM products WHERE smm_auto=0 ORDER BY active DESC, id").fetchall()
    return [product_dict(r) for r in rows]


def h_admin_product_save(c, req):
    b = req["json"]
    pid = b.get("id")
    fields = {
        "name": require_str(b, "name", 2, 80, "Nama produk"),
        "platform": require_str(b, "platform", 1, 30, "Platform"),
        "kind": require_str(b, "kind", 1, 30, "Jenis"),
        "description": (str(b.get("description") or "")).strip()[:240],
        "price": require_int(b, "price", 0, 10**9, "Harga"),
        "price_per": require_int(b, "price_per", 1, 10**6, "Harga per"),
        "unit": require_str(b, "unit", 1, 20, "Satuan"),
        "min_qty": require_int(b, "min_qty", 1, 10**7, "Minimal"),
        "max_qty": require_int(b, "max_qty", 1, 10**7, "Maksimal"),
        "step": require_int(b, "step", 1, 10**6, "Kelipatan"),
        "stock": require_int(b, "stock", 0, 10**9, "Stok"),
        "active": 0 if b.get("active") is False else 1,
        "smm_service_id": re.sub(r"\D", "", str(b.get("smm_service_id") or ""))[:12],
        "smm_type": "komen" if b.get("smm_type") == "komen" else "quantity",
        "smm_cost": require_int(b, "smm_cost", 0, 10**10, "Harga modal") if b.get("smm_cost") not in (None, "") else 0,
    }
    if fields["min_qty"] > fields["max_qty"]:
        raise ApiError(400, "Minimal tidak boleh melebihi maksimal")
    if pid:
        pid = require_int(b, "id", 1, 10**9, "ID produk")
        if not c.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
            raise ApiError(404, "Produk tidak ditemukan")
        sets = ",".join(f"{k}=?" for k in fields)
        c.execute(f"UPDATE products SET {sets} WHERE id=?", (*fields.values(), pid))
    else:
        cols = ",".join(fields) + ",created_at"
        marks = ",".join("?" * (len(fields) + 1))
        pid = c.execute(f"INSERT INTO products({cols}) VALUES({marks})", (*fields.values(), now_iso())).lastrowid
    return product_dict(c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone())


def h_admin_product_delete(c, req, pid):
    if not c.execute("SELECT 1 FROM products WHERE id=?", (pid,)).fetchone():
        raise ApiError(404, "Produk tidak ditemukan")
    c.execute("UPDATE products SET active=0 WHERE id=?", (pid,))
    return {"ok": True, "id": pid, "active": False}


def h_admin_settings_get(c, req):
    return get_settings(c)


def h_admin_settings_save(c, req):
    b = req["json"]
    wa = normalize_wa(str(b.get("wa_number", "")))
    pays = b.get("payments")
    if not isinstance(pays, list) or not (1 <= len(pays) <= 20):
        raise ApiError(400, "Minimal satu metode pembayaran")
    clean = []
    for i, m in enumerate(pays):
        if not isinstance(m, dict):
            raise ApiError(400, "Metode pembayaran tidak valid")
        name = require_str(m, "name", 2, 40, "Nama metode")
        mid = re.sub(r"[^a-z0-9]", "", str(m.get("id") or name).lower())[:20] or f"m{i}"
        clean.append({"id": mid, "name": name, "account": require_str(m, "account", 1, 60, "Nomor/akun"),
                      "holder": require_str(m, "holder", 1, 60, "Atas nama")})
    if len({m["id"] for m in clean}) != len(clean):
        raise ApiError(400, "Nama metode pembayaran tidak boleh kembar")
    set_setting(c, "wa_number", wa)
    set_setting(c, "payments", json.dumps(clean))
    return get_settings(c)


def h_admin_password(c, req):
    b = req["json"]
    user = req["user"]
    old = str(b.get("old_password", ""))
    new = str(b.get("new_password", ""))
    row = c.execute("SELECT * FROM admins WHERE username=?", (user,)).fetchone()
    if not hmac.compare_digest(hash_password(old, row["salt"])[1], row["hash"]):
        raise ApiError(400, "Password lama salah")
    if len(new) < 8 or new == old:
        raise ApiError(400, "Password baru minimal 8 karakter dan berbeda dari yang lama")
    salt, digest = hash_password(new)
    c.execute("UPDATE admins SET salt=?, hash=? WHERE username=?", (salt, digest, user))
    keep = hashlib.sha256(req["token"].encode()).hexdigest()
    c.execute("DELETE FROM sessions WHERE username=? AND token_hash<>?", (user, keep))
    return {"ok": True}


WIB = timezone(timedelta(hours=7))
STATUS_LABEL = {"menunggu_pembayaran": "Menunggu pembayaran", "dibayar": "Dibayar", "diproses": "Diproses",
                "selesai": "Selesai", "batal": "Batal"}
PAID = ("dibayar", "diproses", "selesai")


class RawResponse:
    def __init__(self, body, ctype, filename=None):
        self.body, self.ctype, self.filename = body, ctype, filename


def to_wib(iso):
    return datetime.fromisoformat(iso).astimezone(WIB)


def csv_safe(v):
    # Cegah formula injection di Excel untuk teks dari pembeli.
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def csv_response(rows, filename):
    buf = io.StringIO()
    csv.writer(buf, delimiter=";", lineterminator="\r\n").writerows([[csv_safe(v) for v in r] for r in rows])
    return RawResponse(("\ufeff" + buf.getvalue()).encode("utf-8"), "text/csv; charset=utf-8", filename)


def h_content(c, req):
    return get_content(c)


def h_admin_content_save(c, req):
    b = req["json"]
    testi, faqs = b.get("testimonials"), b.get("faqs")
    if not isinstance(testi, list) or len(testi) > 12 or not isinstance(faqs, list) or len(faqs) > 20:
        raise ApiError(400, "Maksimal 12 testimoni dan 20 FAQ")
    clean_t, clean_f = [], []
    for t in testi:
        if not isinstance(t, dict):
            raise ApiError(400, "Testimoni tidak valid")
        clean_t.append({"name": require_str(t, "name", 2, 40, "Nama testimoni"),
                        "role": require_str(t, "role", 0, 50, "Keterangan testimoni"),
                        "rating": require_int(t, "rating", 1, 5, "Rating"),
                        "text": require_str(t, "text", 5, 300, "Isi testimoni"),
                        "image": testi_image_url(t.get("image"))})
    for f in faqs:
        if not isinstance(f, dict):
            raise ApiError(400, "FAQ tidak valid")
        clean_f.append({"q": require_str(f, "q", 5, 150, "Pertanyaan FAQ"), "a": require_str(f, "a", 5, 600, "Jawaban FAQ")})
    set_setting(c, "testimonials", json.dumps(clean_t))
    set_setting(c, "faqs", json.dumps(clean_f))
    cleanup_images(c)
    return get_content(c)


def cleanup_images(c):
    content = get_content(c)
    urls = [t.get("image") for t in content["testimonials"]] + [g["image"] for g in content["gallery"]]
    urls += [r["image"] for r in c.execute("SELECT image FROM reviews")]
    keep = {u.rsplit("/", 1)[1] for u in urls if u}
    if TESTI_DIR.exists():
        for f in TESTI_DIR.iterdir():
            if f.is_file() and f.name not in keep and time.time() - f.stat().st_mtime > 3600:
                f.unlink()


def save_image(raw):
    data, kind = decode_image(raw)
    TESTI_DIR.mkdir(parents=True, exist_ok=True)
    name = f"{secrets.token_hex(8)}.{kind[0]}"
    (TESTI_DIR / name).write_bytes(data)
    return f"/api/testi-image/{name}"


def h_admin_gallery_save(c, req):
    items = req["json"].get("items")
    if not isinstance(items, list) or len(items) > 30:
        raise ApiError(400, "Maksimal 30 gambar galeri")
    clean = []
    for it in items:
        if not isinstance(it, dict):
            raise ApiError(400, "Item galeri tidak valid")
        img = testi_image_url(it.get("image"))
        if not img:
            raise ApiError(400, "Setiap item galeri wajib punya gambar")
        clean.append({"image": img, "caption": require_str(it, "caption", 0, 80, "Keterangan galeri")})
    set_setting(c, "gallery", json.dumps(clean))
    cleanup_images(c)
    return get_content(c)


def h_public_content(c, req):
    d = get_content(c)
    d["reviews"] = [{"name": r["name"], "role": r["product_name"], "rating": r["rating"], "text": r["text"],
                     "image": r["image"], "verified": True}
                    for r in c.execute("SELECT * FROM reviews WHERE status='approved' ORDER BY id DESC LIMIT 12")]
    return d


def h_review_submit(c, req):
    ip = req["ip"]
    recent = [t for t in _review_attempts.get(ip, []) if time.time() - t < 600]
    if len(recent) >= 6:
        raise ApiError(429, "Terlalu banyak percobaan, coba lagi nanti")
    prune(_review_attempts)
    _review_attempts[ip] = recent + [time.time()]
    b = req["json"]
    code = str(b.get("code", "")).strip().upper()
    wa = normalize_wa(str(b.get("whatsapp", "")))
    o = c.execute("SELECT * FROM orders WHERE code=? AND whatsapp=?", (code, wa)).fetchone()
    if not o:
        raise ApiError(400, "Nomor transaksi dan WhatsApp tidak cocok dengan pesanan mana pun")
    if o["status"] != "selesai":
        raise ApiError(400, "Ulasan bisa dikirim setelah pesanan berstatus selesai")
    if c.execute("SELECT 1 FROM reviews WHERE order_id=?", (o["id"],)).fetchone():
        raise ApiError(400, "Pesanan ini sudah pernah diulas, terima kasih!")
    name = require_str(b, "name", 2, 40, "Nama")
    rating = require_int(b, "rating", 1, 5, "Rating")
    text = require_str(b, "text", 10, 300, "Ulasan")
    image = save_image(b["image"]) if b.get("image") else ""
    c.execute("INSERT INTO reviews(order_id,order_code,name,product_name,rating,text,image,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
              (o["id"], o["code"], name, o["product_name"], rating, text, image, "pending", now_iso()))
    return {"ok": True, "status": "pending"}


def h_admin_reviews(c, req):
    return [{k: r[k] for k in r.keys()} for r in c.execute(
        "SELECT * FROM reviews ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END, id DESC LIMIT 300")]


def h_admin_review_status(c, req):
    b = req["json"]
    rid = require_int(b, "id", 1, 10**9, "ID ulasan")
    if b.get("status") not in ("approved", "rejected", "pending"):
        raise ApiError(400, "Status ulasan tidak valid")
    if not c.execute("UPDATE reviews SET status=? WHERE id=?", (b["status"], rid)).rowcount:
        raise ApiError(404, "Ulasan tidak ditemukan")
    return {"ok": True, "id": rid, "status": b["status"]}


def h_admin_review_delete(c, req):
    rid = require_int(req["json"], "id", 1, 10**9, "ID ulasan")
    if not c.execute("DELETE FROM reviews WHERE id=?", (rid,)).rowcount:
        raise ApiError(404, "Ulasan tidak ditemukan")
    cleanup_images(c)
    return {"ok": True, "id": rid}


def h_public_promos(c, req):
    today = datetime.now(WIB).strftime("%Y-%m-%d")
    out = []
    for p in c.execute("SELECT * FROM promos WHERE active=1 AND public=1 AND (expires='' OR expires>=?)"
                       " AND (quota=0 OR used<quota) ORDER BY id DESC LIMIT 5", (today,)):
        label = f"Diskon {p['value']}%" if p["type"] == "percent" else f"Potongan Rp{p['value']:,}".replace(",", ".")
        out.append({"code": p["code"], "label": label, "description": p["description"], "min_total": p["min_total"],
                    "max_discount": p["max_discount"], "expires": p["expires"]})
    return out


def testi_image_url(v):
    if not v:
        return ""
    m = TESTI_URL_RE.fullmatch(str(v))
    if not m or not (TESTI_DIR / m.group(1)).is_file():
        raise ApiError(400, "Gambar testimoni tidak ditemukan, unggah ulang")
    return m.group(0)


def h_admin_testi_upload(c, req):
    return {"url": save_image(req["json"].get("image"))}


def h_testi_image(name):
    f = TESTI_DIR / name
    if not f.is_file():
        return json_response(404, {"error": "Gambar tidak ditemukan"})
    ctype = next(t for e, t in IMAGE_TYPES.values() if e == f.suffix[1:])
    return 200, [("Content-Type", ctype), ("Cache-Control", "public, max-age=604800, immutable")], f.read_bytes()


def decode_image(raw):
    m = re.fullmatch(r"data:image/(png|jpeg|jpg|webp);base64,([A-Za-z0-9+/=\s]+)", str(raw or ""))
    if not m:
        raise ApiError(400, "Format gambar harus PNG, JPG, atau WEBP")
    try:
        data = base64.b64decode(m.group(2), validate=False)
    except ValueError:
        raise ApiError(400, "Data gambar rusak")
    if not data or len(data) > QRIS_MAX:
        raise ApiError(400, "Ukuran gambar maksimal 2 MB")
    kind = next((v for sig, v in IMAGE_TYPES.items() if data.startswith(sig)), None)
    if not kind or (kind[0] == "webp" and data[8:12] != b"WEBP"):
        raise ApiError(400, "File bukan gambar PNG/JPG/WEBP yang valid")
    return data, kind


def qris_file():
    return next((p for p in UPLOAD_DIR.glob("qris.*") if p.is_file()), None) if UPLOAD_DIR.exists() else None


def h_qris_image(c, req):
    f = qris_file()
    if not f:
        raise ApiError(404, "Gambar QRIS belum diunggah")
    ctype = next(t for e, t in IMAGE_TYPES.values() if e == f.suffix[1:])
    return RawResponse(f.read_bytes(), ctype)


def h_admin_qris_upload(c, req):
    data, kind = decode_image(req["json"].get("image"))
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    old = qris_file()
    tmp = UPLOAD_DIR / f".qris.{kind[0]}.tmp"
    tmp.write_bytes(data)
    if old:
        old.unlink()
    tmp.replace(UPLOAD_DIR / f"qris.{kind[0]}")
    set_setting(c, "qris_image", f"/api/qris-image?v={int(time.time())}")
    return get_settings(c)


def h_admin_qris_delete(c, req):
    f = qris_file()
    if f:
        f.unlink()
    set_setting(c, "qris_image", "")
    return get_settings(c)


def h_admin_revenue(c, req):
    try:
        n = min(max(int(req["query"].get("months", 12)), 1), 24)
    except ValueError:
        raise ApiError(400, "Parameter months harus angka")
    now = datetime.now(WIB)
    keys = []
    y, mo = now.year, now.month
    for _ in range(n):
        keys.append(f"{y:04d}-{mo:02d}")
        y, mo = (y - 1, 12) if mo == 1 else (y, mo - 1)
    keys.reverse()
    data = {k: {"month": k, "revenue": 0, "cost": 0, "profit": 0, "orders": 0, "paid_orders": 0, "uncosted": 0} for k in keys}
    for o in c.execute("SELECT status,total,cost,created_at FROM orders").fetchall():
        d = data.get(to_wib(o["created_at"]).strftime("%Y-%m"))
        if not d:
            continue
        d["orders"] += 1
        if o["status"] in PAID:
            d["paid_orders"] += 1
            d["revenue"] += o["total"]
            d["cost"] += o["cost"]
            d["uncosted"] += not o["cost"]
            d["profit"] += o["total"] - o["cost"]
    return list(data.values())


def h_admin_export(c, req):
    kind = req["query"].get("type", "orders")
    month = req["query"].get("month", "")
    if kind == "orders":
        if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", month):
            raise ApiError(400, "Format bulan harus YYYY-MM")
        rows = [["No. Transaksi", "Tanggal (WIB)", "Pembeli", "WhatsApp", "Layanan", "Jumlah", "Satuan", "Tujuan",
                 "Catatan", "Metode Bayar", "Status", "Subtotal (Rp)", "Diskon (Rp)", "Kode Promo", "Total (Rp)", "Bukti Transfer"]]
        total_all = total_paid = 0
        for o in c.execute("SELECT * FROM orders ORDER BY id").fetchall():
            t = to_wib(o["created_at"])
            if t.strftime("%Y-%m") != month:
                continue
            rows.append([o["code"], t.strftime("%Y-%m-%d %H:%M"), o["buyer_name"], o["whatsapp"], o["product_name"], o["qty"],
                         o["unit"], o["target"], o["note"], o["payment_method"].upper(), STATUS_LABEL.get(o["status"], o["status"]),
                         o["subtotal"] if o["subtotal"] is not None else o["total"], o["discount"], o["promo_code"], o["total"],
                         "Ada (" + to_wib(o["proof_at"]).strftime("%Y-%m-%d %H:%M") + ")" if o["proof_image"] else "Belum"])
            total_all += o["total"]
            total_paid += o["total"] if o["status"] in PAID else 0
        rows += [[], ["Jumlah pesanan", len(rows) - 1], ["Total nilai pesanan (Rp)", total_all],
                 ["Pendapatan (dibayar/diproses/selesai) (Rp)", total_paid]]
        return csv_response(rows, f"akszyn-pesanan-{month}.csv")
    if kind == "monthly":
        months = {}
        for o in c.execute("SELECT status,total,cost,created_at FROM orders").fetchall():
            key = to_wib(o["created_at"]).strftime("%Y-%m")
            m = months.setdefault(key, {"n": 0, "paid_n": 0, "done": 0, "cancel": 0, "pending": 0, "revenue": 0, "cost": 0})
            m["n"] += 1
            if o["status"] in PAID:
                m["paid_n"] += 1
                m["revenue"] += o["total"]
                m["cost"] += o["cost"]
            m["done"] += o["status"] == "selesai"
            m["cancel"] += o["status"] == "batal"
            m["pending"] += o["status"] == "menunggu_pembayaran"
        rows = [["Bulan", "Total Pesanan", "Pesanan Dibayar", "Selesai", "Menunggu", "Batal", "Pendapatan (Rp)", "Modal Panel (Rp)", "Laba Bersih (Rp)",
                 "Rata-rata per Pesanan Dibayar (Rp)"]]
        for k in sorted(months, reverse=True):
            m = months[k]
            rows.append([k, m["n"], m["paid_n"], m["done"], m["pending"], m["cancel"], m["revenue"], m["cost"], m["revenue"] - m["cost"],
                         m["revenue"] // m["paid_n"] if m["paid_n"] else 0])
        rows += [[], ["Total pendapatan (Rp)", sum(m["revenue"] for m in months.values())],
                 ["Total laba bersih (Rp)", sum(m["revenue"] - m["cost"] for m in months.values())]]
        return csv_response(rows, f"akszyn-ringkasan-bulanan-{datetime.now(WIB):%Y%m%d}.csv")
    raise ApiError(400, "Jenis laporan tidak valid")


# ================= Integrasi pusatpanelsmm.com =================
SMM_URL = os.environ.get("SMM_API_URL") or "https://pusatpanelsmm.com/api/json.php"
SMM_FINAL = {"success": "selesai", "canceled": "batal", "cancelled": "batal"}
SMM_QUEUE = queue.Queue()


def smm_settings(c):
    s = {r["key"]: r["value"] for r in c.execute("SELECT key,value FROM settings WHERE key LIKE 'smm_%'")}
    s["smm_api_key"] = os.environ.get("SMM_API_KEY") or s.get("smm_api_key", "")
    s["smm_secret_key"] = os.environ.get("SMM_SECRET_KEY") or s.get("smm_secret_key", "")
    return s


def smm_call(creds, action, fields=None):
    """POST multipart/form-data ke panel; sukses dibaca dari 'status' JSON. Dipanggil TANPA memegang _db_lock."""
    if not creds.get("smm_api_key") or not creds.get("smm_secret_key"):
        raise ApiError(400, "Kunci API pusatpanelsmm.com belum diisi (Admin → Pengaturan)")
    payload = {"api_key": creds["smm_api_key"], "secret_key": creds["smm_secret_key"], "action": action}
    payload.update({k: str(v) for k, v in (fields or {}).items()})
    boundary = "----akszyn" + secrets.token_hex(12)
    parts = [f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n' for k, v in payload.items()]
    body = ("".join(parts) + f"--{boundary}--\r\n").encode("utf-8")
    rq = urllib.request.Request(SMM_URL, data=body, method="POST", headers={
        "Content-Type": f"multipart/form-data; boundary={boundary}", "User-Agent": "AkszynStore/1.0"})
    try:
        with urllib.request.urlopen(rq, timeout=30) as resp:
            raw = resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(424, f"Gagal terhubung ke pusatpanelsmm.com: {getattr(e, 'reason', e)}")
    try:
        data = json.loads(raw.decode("utf-8"))
    except ValueError:
        raise ApiError(424, "Respon pusatpanelsmm.com bukan JSON")
    if not isinstance(data, dict) or data.get("status") is not True:
        d = data.get("data") if isinstance(data, dict) else None
        raise ApiError(400, "Panel: " + ((d.get("msg") if isinstance(d, dict) else None) or "permintaan ditolak"))
    return data.get("data")


def smm_should_forward(c, o):
    s = smm_settings(c)
    p = c.execute("SELECT smm_service_id FROM products WHERE id=?", (o["product_id"],)).fetchone()
    return s.get("smm_auto_forward") == "1" and bool(p and p["smm_service_id"]) and not o["smm_order_id"] \
        and o["smm_status"] != "mengirim"


def smm_forward(oid):
    """Kirim satu pesanan ke panel. Klaim atomik dulu agar tidak terkirim dobel."""
    with _db_lock, db() as c:
        o = c.execute("SELECT o.*, p.smm_service_id AS sid, p.smm_type AS stype FROM orders o LEFT JOIN products p ON p.id=o.product_id"
                      " WHERE o.id=?", (oid,)).fetchone()
        if not o:
            raise ApiError(404, "Pesanan tidak ditemukan")
        if o["smm_order_id"]:
            raise ApiError(400, f"Pesanan sudah diteruskan ke panel (ID {o['smm_order_id']})")
        if not o["sid"]:
            raise ApiError(400, "Produk ini belum ditautkan ke ID layanan panel")
        if o["status"] not in ("dibayar", "diproses"):
            raise ApiError(400, "Hanya pesanan Dibayar/Diproses yang bisa diteruskan")
        if not c.execute("UPDATE orders SET smm_status='mengirim', smm_error='' WHERE id=? AND smm_order_id='' AND smm_status<>'mengirim'",
                         (oid,)).rowcount:
            raise ApiError(409, "Pesanan sedang dikirim ke panel")
        creds = smm_settings(c)
    fields = {"service": o["sid"], "data": o["target"]}
    if o["stype"] == "komen":
        fields["komen"] = o["comments"]
    else:
        fields["quantity"] = o["qty"]
    try:
        res = smm_call(creds, "order", fields)
        panel_id = str((res or {}).get("id") or "")
        if not panel_id:
            raise ApiError(424, "Panel tidak mengembalikan ID order")
    except ApiError as e:
        with _db_lock, db() as c:
            c.execute("UPDATE orders SET smm_status='gagal', smm_error=? WHERE id=?", (e.message[:200], oid))
        raise
    with _db_lock, db() as c:
        c.execute("UPDATE orders SET smm_order_id=?, smm_status='Pending', smm_start_count=?, smm_error='', smm_checked_at=?, "
                  "status=CASE WHEN status='dibayar' THEN 'diproses' ELSE status END, updated_at=? WHERE id=?",
                  (panel_id, str(res.get("start_count", "")), now_iso(), now_iso(), oid))
    return panel_id


def smm_check(oid):
    with _db_lock, db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not o or not o["smm_order_id"]:
            raise ApiError(400, "Pesanan belum diteruskan ke panel")
        creds = smm_settings(c)
    st = smm_call(creds, "status", {"id": o["smm_order_id"]}) or {}
    panel_status = str(st.get("status", ""))
    with _db_lock, db() as c:
        o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        c.execute("UPDATE orders SET smm_status=?, smm_start_count=?, smm_remains=?, smm_checked_at=? WHERE id=?",
                  (panel_status, str(st.get("start_count", "")), str(st.get("remains", "")), now_iso(), oid))
        new = SMM_FINAL.get(panel_status.lower())
        if new and o["status"] in ("dibayar", "diproses") and new != o["status"]:
            apply_status(c, o, new)
    return {"smm_status": panel_status, "start_count": st.get("start_count"), "remains": st.get("remains"), "status": new or o["status"]}


def smm_refresh_balance(creds=None):
    p = smm_call(creds or with_creds(), "profile") or {}
    try:
        bal = int(float(p.get("balance") or 0))
    except (TypeError, ValueError):
        raise ApiError(424, "Saldo dari panel tidak valid")
    with _db_lock, db() as c:
        set_setting(c, "smm_balance", str(bal))
        set_setting(c, "smm_balance_at", now_iso())
    _balance_next[0] = time.time() + 600
    return p, bal


_balance_next = [0]
_pay_next = [0]
_catalog_next = [0]


def smm_worker():
    """Thread latar: antrean penerusan order + pengecekan status berkala + saldo."""
    last_poll = 0
    while True:
        try:
            oid = SMM_QUEUE.get(timeout=5)
            try:
                smm_forward(oid)
                _balance_next[0] = 0
            except ApiError as e:
                sys.stderr.write(f"[smm] gagal meneruskan order {oid}: {e.message}\n")
        except queue.Empty:
            pass
        try:
            with _db_lock, db() as c:
                s = smm_settings(c)
                interval = max(30, int(s.get("smm_interval") or 120))
                due = s.get("smm_auto_status") == "1" and time.time() - last_poll >= interval
                ids = [r["id"] for r in c.execute(
                    "SELECT id FROM orders WHERE smm_order_id<>'' AND status IN ('dibayar','diproses') "
                    "AND lower(smm_status) NOT IN ('success','canceled','cancelled','partial') ORDER BY id LIMIT 50")] if due else []
            if due:
                last_poll = time.time()
                for oid in ids:
                    try:
                        smm_check(oid)
                    except ApiError as e:
                        sys.stderr.write(f"[smm] cek status order {oid}: {e.message}\n")
            if time.time() >= _pay_next[0] and gateway_on():
                _pay_next[0] = time.time() + 60
                with _db_lock, db() as c:
                    codes = [r["code"] for r in c.execute("SELECT code FROM orders WHERE payment_method='otomatis' AND status='menunggu_pembayaran'"
                                                          " AND pay_token<>'' ORDER BY id DESC LIMIT 30")]
                for code in codes:
                    try:
                        mt_reconcile(code)
                    except ApiError as e:
                        sys.stderr.write(f"[midtrans] cek {code}: {e.message}\n")
            if time.time() >= _catalog_next[0]:
                creds = with_creds()
                _catalog_next[0] = time.time() + 600
                if creds.get("smm_catalog_auto") == "1" and creds.get("smm_api_key") and creds.get("smm_secret_key"):
                    last = creds.get("smm_catalog_at") or ""
                    hours = max(1, int(creds.get("smm_catalog_hours") or 6))
                    if not last or (datetime.now(timezone.utc) - datetime.fromisoformat(last)).total_seconds() >= hours * 3600:
                        try:
                            r = smm_sync_catalog(creds)
                            sys.stderr.write(f"[smm] katalog disinkron: {r}\n")
                        except ApiError as e:
                            sys.stderr.write(f"[smm] sinkron katalog: {e.message}\n")
            if time.time() >= _balance_next[0]:
                creds = with_creds()
                if creds.get("smm_api_key") and creds.get("smm_secret_key"):
                    try:
                        smm_refresh_balance(creds)
                    except ApiError as e:
                        _balance_next[0] = time.time() + 300
                        sys.stderr.write(f"[smm] cek saldo: {e.message}\n")
                else:
                    _balance_next[0] = time.time() + 60
        except Exception as e:  # thread tidak boleh mati
            sys.stderr.write(f"[smm] worker error: {e}\n")


def start_smm_worker():
    if os.environ.get("SMM_WORKER", "1") != "0":
        threading.Thread(target=smm_worker, name="smm-worker", daemon=True).start()


def mask_key(v):
    return (v[:8] + "...") if v else ""


def h_smm_config_get(c, req):
    s = smm_settings(c)
    return {"api_key": mask_key(s["smm_api_key"]), "secret_key": mask_key(s["smm_secret_key"]),
            "from_env": bool(os.environ.get("SMM_API_KEY")), "markup": int(s.get("smm_markup") or 0), "markup_platform": markup_map(s),
            "auto_forward": s.get("smm_auto_forward") == "1", "auto_status": s.get("smm_auto_status") == "1",
            "interval": int(s.get("smm_interval") or 120), "balance_min": int(s.get("smm_balance_min") or 0),
            "catalog_auto": s.get("smm_catalog_auto") == "1", "catalog_hours": int(s.get("smm_catalog_hours") or 6),
            "catalog_result": json.loads(s.get("smm_catalog_result") or "null")}


def h_smm_config_save(c, req):
    b = req["json"]
    for key, field in (("smm_api_key", "api_key"), ("smm_secret_key", "secret_key")):
        v = str(b.get(field) or "").strip()
        if v and not v.endswith("..."):
            if len(v) > 200:
                raise ApiError(400, "Kunci terlalu panjang")
            set_setting(c, key, v)
    set_setting(c, "smm_markup", str(require_int(b, "markup", 0, 1000, "Markup")))
    if isinstance(b.get("markup_platform"), dict):
        mp = {}
        for k, v in b["markup_platform"].items():
            if k not in PLATFORMS + ("website", "lainnya") or v in (None, ""):
                continue
            mp[k] = require_int({"v": v}, "v", 0, 1000, f"Markup {k}")
        set_setting(c, "smm_markup_platform", json.dumps(mp))
    set_setting(c, "smm_interval", str(require_int(b, "interval", 30, 3600, "Interval")))
    if b.get("balance_min") not in (None, ""):
        set_setting(c, "smm_balance_min", str(require_int(b, "balance_min", 0, 10**10, "Batas saldo")))
    set_setting(c, "smm_auto_forward", "1" if b.get("auto_forward") else "0")
    if "catalog_auto" in b:
        set_setting(c, "smm_catalog_auto", "1" if b.get("catalog_auto") else "0")
    if b.get("catalog_hours") not in (None, ""):
        set_setting(c, "smm_catalog_hours", str(require_int(b, "catalog_hours", 1, 168, "Interval sinkron katalog")))
    set_setting(c, "smm_auto_status", "1" if b.get("auto_status") else "0")
    reprice_auto(c)
    return h_smm_config_get(c, req)


def with_creds():
    with _db_lock, db() as c:
        return smm_settings(c)


def h_smm_test(req):
    p, bal = smm_refresh_balance()
    return {"ok": True, "username": p.get("username"), "balance": bal}


def h_smm_balance(c, req):
    s = smm_settings(c)
    bal = int(s["smm_balance"]) if (s.get("smm_balance") or "").lstrip("-").isdigit() else None
    th = int(s.get("smm_balance_min") or 0)
    q = c.execute("SELECT COALESCE(SUM(o.cost),0) AS cost, COUNT(*) AS n FROM orders o JOIN products p ON p.id=o.product_id"
                  " WHERE p.smm_service_id<>'' AND o.smm_order_id='' AND o.status IN ('menunggu_pembayaran','dibayar','diproses')").fetchone()
    failed = c.execute("SELECT COUNT(*) FROM orders WHERE smm_order_id='' AND status IN ('dibayar','diproses')"
                       " AND lower(smm_error) LIKE '%saldo%'").fetchone()[0]
    configured = bool(s["smm_api_key"] and s["smm_secret_key"])
    if not configured or bal is None:
        level = "unknown" if not failed else "critical"
    elif failed or bal < q["cost"] or bal <= 0:
        level = "critical"
    elif bal < th:
        level = "low"
    else:
        level = "ok"
    return {"configured": configured, "balance": bal, "checked_at": s.get("smm_balance_at") or "", "threshold": th,
            "pending_cost": q["cost"], "pending_orders": q["n"], "failed_saldo": failed, "level": level}


def h_smm_balance_refresh(req):
    smm_refresh_balance()
    with _db_lock, db() as c:
        return h_smm_balance(c, req)


TRACK_STEPS = ["menunggu_pembayaran", "dibayar", "diproses", "selesai"]


def track_limit(req, n=40, bucket=None):
    bucket = _track_attempts if bucket is None else bucket
    ip = req["ip"]
    recent = [t for t in bucket.get(ip, []) if time.time() - t < 600]
    if len(recent) >= n:
        raise ApiError(429, "Terlalu sering mengecek, coba lagi beberapa menit lagi")
    prune(bucket)
    bucket[ip] = recent + [time.time()]


def h_order_track(req):
    track_limit(req)
    b = req["json"]
    code = str(b.get("code") or "").strip().upper()
    if not re.fullmatch(r"AKZ-\d{6}-[0-9A-F]{6}", code):
        raise ApiError(400, "Format nomor transaksi tidak valid (contoh AKZ-261101-A1B2C3)")
    wa = normalize_wa(str(b.get("whatsapp") or ""))
    with _db_lock, db() as c:
        expire_unpaid(c)
        o = c.execute("SELECT * FROM orders WHERE code=? AND whatsapp=?", (code, wa)).fetchone()
    if not o:
        raise ApiError(404, "Pesanan tidak ditemukan. Periksa nomor transaksi dan nomor WhatsApp")
    if o["payment_method"] == "otomatis" and o["status"] == "menunggu_pembayaran" and o["pay_token"] and gateway_on():
        try:
            o = mt_reconcile(o["code"]) or o
        except ApiError:
            pass
    fresh = o["smm_checked_at"]
    stale = not fresh or (datetime.now(timezone.utc) - datetime.fromisoformat(fresh)).total_seconds() > 60
    if o["smm_order_id"] and o["status"] in ("dibayar", "diproses") and stale \
            and o["smm_status"].lower() not in ("success", "canceled", "cancelled", "partial"):
        try:
            smm_check(o["id"])
        except ApiError:
            pass
        with _db_lock, db() as c:
            o = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
    try:
        remains = max(0, int(float(o["smm_remains"]))) if o["smm_remains"] else None
    except ValueError:
        remains = None
    delivered = o["qty"] if o["status"] == "selesai" else (max(0, o["qty"] - remains) if remains is not None and o["smm_order_id"] else None)
    return {"code": o["code"], "product_name": o["product_name"], "qty": o["qty"], "unit": o["unit"], "total": o["total"],
            "target": o["target"], "status": o["status"], "status_label": STATUS_LABEL.get(o["status"], o["status"]),
            "steps": TRACK_STEPS, "created_at": o["created_at"], "updated_at": o["updated_at"],
            "proof_uploaded": bool(o["proof_image"]), "in_panel": bool(o["smm_order_id"]),
            "panel_status": o["smm_status"] if o["smm_order_id"] else "", "start_count": o["smm_start_count"],
            "remains": remains, "delivered": delivered,
            "progress": 100 if o["status"] == "selesai" else (round(delivered * 100 / o["qty"]) if delivered is not None and o["qty"] else None),
            "checked_at": o["smm_checked_at"] if o["smm_order_id"] else "",
            "auto_pay": o["payment_method"] == "otomatis", "pay_status": o["pay_status"],
            "pay_url": o["pay_url"] if o["status"] == "menunggu_pembayaran" else "", "paid_at": o["paid_at"]}


def qty_kind(text):
    t = str(text or "").lower()
    return next((v for k, v in (("follower", "followers"), ("subscriber", "followers"), ("member", "followers"), ("like", "likes"),
                                 ("view", "views"), ("comment", "comment"), ("komen", "comment")) if k in t), None)


def guess_kind(cat, name):
    t = f"{cat} {name}".lower()
    for k in ("comment", "komen"):
        if k in t:
            return "comment"
    for k, v in (("follower", "followers"), ("subscriber", "followers"), ("like", "likes"), ("view", "views")):
        if k in t:
            return v
    return "lainnya"


def h_smm_services(req):
    s = with_creds()
    data = smm_call(s, "services")
    if not isinstance(data, list):
        raise ApiError(424, "Data layanan panel tidak valid")
    kws = str(req["json"].get("keyword") or "").lower().split()
    markup = int(s.get("smm_markup") or 0)
    with _db_lock, db() as c:
        linked = {r["smm_service_id"]: r["id"] for r in c.execute("SELECT id,smm_service_id FROM products WHERE smm_service_id<>''")}
    out = []
    for sv in data:
        text = f"{sv.get('category', '')} {sv.get('name', '')}".lower()
        if kws and not all(k in text for k in kws):
            continue
        cost = int(float(sv.get("price") or 0))
        out.append({"id": str(sv.get("id")), "category": sv.get("category"), "name": sv.get("name"), "note": sv.get("note"),
                    "min": int(float(sv.get("min") or 1)), "max": int(float(sv.get("max") or 1)), "cost": cost,
                    "sell": sell_price(cost, markup_for(s, detect_platform(sv.get("tipe_logo"), sv.get("category"), sv.get("name")))), "logo": sv.get("tipe_logo"), "speed": sv.get("speed"),
                    "kind": guess_kind(sv.get("category", ""), sv.get("name", "")), "linked_product": linked.get(str(sv.get("id")))})
        if len(out) >= 200:
            break
    return {"total": len(data), "markup": markup, "items": out}


def h_smm_import(c, req):
    b = req["json"]
    sid = re.sub(r"\D", "", str(b.get("id") or ""))
    if not sid:
        raise ApiError(400, "ID layanan panel wajib")
    if c.execute("SELECT 1 FROM products WHERE smm_service_id=?", (sid,)).fetchone():
        raise ApiError(400, "Layanan ini sudah diimpor")
    kind = b.get("kind") if b.get("kind") in ("followers", "likes", "views", "comment", "lainnya") else "lainnya"
    logo = str(b.get("logo") or "").lower()
    platform = detect_platform(logo, b.get("category"), b.get("name"))
    mn, mx = require_int(b, "min", 1, 10**8, "Min"), require_int(b, "max", 1, 10**8, "Max")
    komen = kind == "comment"
    fields = {"name": require_str(b, "name", 2, 300, "Nama")[:80], "platform": platform, "kind": kind,
              "description": str(b.get("category") or "")[:240], "price": require_int(b, "sell", 0, 10**10, "Harga jual"),
              "price_per": 1000, "unit": "komentar" if komen else (kind if kind != "lainnya" else "unit"),
              "min_qty": mn, "max_qty": min(mx, 10**7), "step": 1, "stock": 10**9 if not komen else 10**6, "active": 1,
              "smm_service_id": sid, "smm_type": "komen" if komen else "quantity",
              "smm_cost": require_int(b, "cost", 0, 10**10, "Harga modal"), "category": str(b.get("category") or "")[:120]}
    pid = c.execute(f"INSERT INTO products({','.join(fields)},created_at) VALUES({','.join('?' * (len(fields) + 1))})",
                    (*fields.values(), now_iso())).lastrowid
    return product_dict(c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone())


def h_smm_reprice(req):
    s = with_creds()
    data = {str(x.get("id")): x for x in (smm_call(s, "services") or [])}
    markup = int(s.get("smm_markup") or 0)
    changed, missing = 0, []
    with _db_lock, db() as c:
        for p in c.execute("SELECT id,name,smm_service_id,platform FROM products WHERE smm_service_id<>''").fetchall():
            sv = data.get(p["smm_service_id"])
            if not sv:
                missing.append(p["name"])
                continue
            cost = int(float(sv.get("price") or 0))
            c.execute("UPDATE products SET smm_cost=?, price=?, min_qty=MAX(min_qty,?) WHERE id=?",
                      (cost, sell_price(cost, markup_for(s, p["platform"])), int(float(sv.get("min") or 1)), p["id"]))
            changed += 1
    return {"updated": changed, "missing": missing, "markup": markup}


def h_smm_forward(req):
    oid = require_int(req["json"], "id", 1, 10**12, "ID pesanan")
    return {"ok": True, "smm_order_id": smm_forward(oid)}


def h_smm_check(req):
    return smm_check(require_int(req["json"], "id", 1, 10**12, "ID pesanan"))


# ================= Pembayaran otomatis Midtrans Snap =================
def mt_call(method, url, payload=None):
    sk, _, _ = mt_keys()
    if not sk:
        raise ApiError(400, "Pembayaran otomatis belum dikonfigurasi")
    rq = urllib.request.Request(url, data=json.dumps(payload).encode() if payload is not None else None, method=method, headers={
        "Accept": "application/json", "Content-Type": "application/json",
        "Authorization": "Basic " + base64.b64encode((sk + ":").encode()).decode()})
    try:
        with urllib.request.urlopen(rq, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read().decode("utf-8"))
        except ValueError:
            d = {}
        if d.get("status_code"):
            return d
        raise ApiError(424, "Midtrans: " + "; ".join(d.get("error_messages") or [str(e.code)]))
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ApiError(424, f"Gagal terhubung ke Midtrans: {getattr(e, 'reason', e)}")


def mt_hosts():
    prod = mt_keys()[2]
    return ("https://app.midtrans.com" if prod else "https://app.sandbox.midtrans.com",
            "https://api.midtrans.com" if prod else "https://api.sandbox.midtrans.com")


def mark_paid(c, o, pay_status, pay_type):
    if o["status"] in ("menunggu_pembayaran", "batal"):
        try:
            apply_status(c, o, "dibayar")
        except ApiError:
            c.execute("UPDATE orders SET status='dibayar', updated_at=? WHERE id=?", (now_iso(), o["id"]))
    c.execute("UPDATE orders SET pay_status=?, pay_type=?, paid_at=CASE WHEN paid_at='' THEN ? ELSE paid_at END WHERE id=?",
              (pay_status, pay_type, now_iso(), o["id"]))
    o = c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()
    if o["status"] == "dibayar" and smm_should_forward(c, o):
        SMM_QUEUE.put(o["id"])


def mt_apply(code, st):
    """Terapkan status resmi dari Status API Midtrans (idempoten, tidak mundur dari lunas)."""
    ts = str(st.get("transaction_status") or "").lower()
    fraud = str(st.get("fraud_status") or "accept").lower()
    with _db_lock, db() as c:
        o = c.execute("SELECT * FROM orders WHERE code=?", (code,)).fetchone()
        if not o or o["payment_method"] != "otomatis" or o["paid_at"]:
            return o
        try:
            gross = int(float(st.get("gross_amount") or 0))
        except ValueError:
            gross = -1
        if ts in ("settlement", "capture") and fraud == "accept" and gross == o["total"]:
            mark_paid(c, o, ts, str(st.get("payment_type") or ""))
        elif ts in ("expire", "cancel", "deny", "failure"):
            if o["status"] == "menunggu_pembayaran":
                apply_status(c, o, "batal")
            c.execute("UPDATE orders SET pay_status=? WHERE id=?", (ts, o["id"]))
        elif ts:
            c.execute("UPDATE orders SET pay_status=?, pay_type=? WHERE id=?", (ts, str(st.get("payment_type") or ""), o["id"]))
        return c.execute("SELECT * FROM orders WHERE id=?", (o["id"],)).fetchone()


def mt_reconcile(code):
    st = mt_call("GET", mt_hosts()[1] + "/v2/" + urllib.parse.quote(code) + "/status")
    if str(st.get("status_code")) == "404":
        return None
    return mt_apply(code, st)


def h_pay_create(req):
    track_limit(req, 40, _pay_attempts)
    b = req["json"]
    code = str(b.get("code") or "").strip().upper()
    wa = normalize_wa(str(b.get("whatsapp") or ""))
    with _db_lock, db() as c:
        o = c.execute("SELECT * FROM orders WHERE code=? AND whatsapp=?", (code, wa)).fetchone()
        if not o:
            raise ApiError(404, "Pesanan tidak ditemukan")
        if o["payment_method"] != "otomatis":
            raise ApiError(400, "Pesanan ini memakai pembayaran manual")
        if o["status"] != "menunggu_pembayaran":
            return {"paid": o["status"] in PAID, "status": o["status"]}
        if o["pay_token"]:
            return {"token": o["pay_token"], "redirect_url": o["pay_url"]}
        if o["total"] <= 0:
            mark_paid(c, o, "gratis", "promo")
            return {"paid": True, "status": "dibayar"}
        if not c.execute("UPDATE orders SET pay_status='membuat' WHERE id=? AND pay_token='' AND pay_status<>'membuat'", (o["id"],)).rowcount:
            raise ApiError(409, "Pembayaran sedang disiapkan, coba lagi sebentar")
    origin = ("https://" + req["host"]) if req["host"] else ""
    payload = {"transaction_details": {"order_id": o["code"], "gross_amount": o["total"]},
               "item_details": [{"id": str(o["product_id"]), "price": o["total"], "quantity": 1, "name": o["product_name"][:50]}],
               "customer_details": {"first_name": o["buyer_name"][:50], "phone": "+" + o["whatsapp"]},
               "expiry": {"unit": "hour", "duration": 24}}
    if origin:
        payload["callbacks"] = {"finish": origin + "/lacak?code=" + o["code"]}
    try:
        res = mt_call("POST", mt_hosts()[0] + "/snap/v1/transactions", payload)
        if not res.get("token"):
            raise ApiError(424, "Midtrans: " + "; ".join(res.get("error_messages") or ["token tidak diterima"]))
    except ApiError:
        with _db_lock, db() as c:
            c.execute("UPDATE orders SET pay_status='' WHERE id=?", (o["id"],))
        raise
    with _db_lock, db() as c:
        c.execute("UPDATE orders SET pay_token=?, pay_url=?, pay_status='pending' WHERE id=?", (res["token"], res.get("redirect_url", ""), o["id"]))
    return {"token": res["token"], "redirect_url": res.get("redirect_url", "")}


def h_pay_notify(req):
    n = req["json"]
    sk = mt_keys()[0]
    raw = str(n.get("order_id", "")) + str(n.get("status_code", "")) + str(n.get("gross_amount", "")) + sk
    if not sk or not hmac.compare_digest(str(n.get("signature_key", "")), hashlib.sha512(raw.encode()).hexdigest()):
        raise ApiError(403, "Signature tidak valid")
    mt_reconcile(str(n.get("order_id")))
    return {"ok": True}


def h_pay_status(req):
    track_limit(req, 150, _pay_status_attempts)
    b = req["json"]
    code = str(b.get("code") or "").strip().upper()
    wa = normalize_wa(str(b.get("whatsapp") or ""))
    with _db_lock, db() as c:
        o = c.execute("SELECT * FROM orders WHERE code=? AND whatsapp=?", (code, wa)).fetchone()
    if not o:
        raise ApiError(404, "Pesanan tidak ditemukan")
    if o["payment_method"] == "otomatis" and o["status"] == "menunggu_pembayaran" and o["pay_token"]:
        o = mt_reconcile(code) or o
    return {"status": o["status"], "pay_status": o["pay_status"], "paid": o["status"] in PAID}


def h_admin_gateway(c, req):
    sk, ck, prod = mt_keys()
    host = req["host"]
    return {"enabled": gateway_on(), "keys_set": bool(sk or ck), "mode": "production" if prod else "sandbox", "server_key": mask_key(sk), "client_key": mask_key(ck),
            "notify_url": ("https://" + host if host else "") + "/api/payment/midtrans"}


# ================= Sinkron katalog penuh dari panel =================
PLATFORMS = ("instagram", "tiktok", "youtube", "facebook", "twitter", "telegram", "shopee", "spotify", "threads", "whatsapp", "discord",
             "twitch", "linkedin", "soundcloud", "pinterest", "reddit", "kick")


def first_platform(text):
    t = str(text or "").lower()
    hits = [(t.find(p), p) for p in PLATFORMS if re.search(r"(?<![a-z])" + p + r"(?![a-z])", t)]
    hits = [(m.start(), p) for _, p in hits for m in [re.search(r"(?<![a-z])" + p + r"(?![a-z])", t)]]
    m = re.search(r"(?<![a-z0-9])x\.com|(?<![a-z0-9])x\s*(\(twitter\)|followers|likes|retweets?|views|tweets?|komen|comments?)\b", t)
    if m:
        hits.append((m.start(), "twitter"))
    return min(hits)[1] if hits else None


def detect_platform(logo, category="", name=""):
    cp, np = first_platform(category), first_platform(name)
    if not cp and re.search(r"traffic|website", str(category or "").lower()):
        return "website"
    return np or cp or first_platform(logo) or "lainnya"


def markup_map(s):
    try:
        m = json.loads(s.get("smm_markup_platform") or "{}")
    except ValueError:
        return {}
    return m if isinstance(m, dict) else {}


def markup_for(s, platform):
    m = markup_map(s)
    return int(m[platform]) if platform in m else int(s.get("smm_markup") or 0)


def sell_price(cost, pct):
    return -(-cost * (100 + pct) // 10000) * 100


def reprice_auto(c):
    s = smm_settings(c)
    n = 0
    for r in c.execute("SELECT id, platform, smm_cost FROM products WHERE smm_auto=1").fetchall():
        price = sell_price(r["smm_cost"], markup_for(s, r["platform"]))
        n += c.execute("UPDATE products SET price=? WHERE id=? AND price<>?", (price, r["id"], price)).rowcount
    return n


def parse_speed(v):
    m = re.match(r"\s*(\d+)\s*(detik|menit|jam|hari)", str(v or "").lower())
    return max(1, int(m.group(1)) * {"detik": 1, "menit": 60, "jam": 3600, "hari": 86400}[m.group(2)] // 60) if m else 0


def smm_sync_catalog(creds=None):
    s = creds or with_creds()
    data = smm_call(s, "services")
    if not isinstance(data, list):
        raise ApiError(424, "Data layanan panel tidak valid")
    markup = int(s.get("smm_markup") or 0)
    added = updated = hidden = 0
    seen = set()
    with _db_lock, db() as c:
        rows = {r["smm_service_id"]: r for r in c.execute("SELECT id,smm_service_id,smm_auto FROM products WHERE smm_service_id<>''")}
        for sv in data:
            sid = re.sub(r"\D", "", str(sv.get("id") or ""))
            if not sid or sid in seen or str(sv.get("tipe_menu") or "1") not in ("1", "2"):
                continue
            seen.add(sid)
            try:
                cost = int(float(sv.get("price") or 0))
                mn, mx = max(1, int(float(sv.get("min") or 1))), max(1, int(float(sv.get("max") or 1)))
            except ValueError:
                continue
            menu = str(sv.get("tipe_menu") or "1")
            name, cat = str(sv.get("name") or f"Layanan {sid}")[:80], str(sv.get("category") or "Lainnya")[:120]
            komen = menu == "2"
            kind = "comment" if komen else (qty_kind(name) or qty_kind(cat) or "lainnya")
            unit = "komentar" if kind == "comment" else (kind if kind != "lainnya" else "unit")
            plat = detect_platform(sv.get("tipe_logo"), cat, name)
            price = sell_price(cost, markup_for(s, plat))
            speed = str(sv.get("speed") or "")[:40]
            spd, refill = parse_speed(speed), int(str(sv.get("refill")).lower() in ("true", "1", "yes"))
            desc = htmllib.unescape(re.sub(r"<[^>]+>", "", re.sub(r"(?i)<br\s*/?>", "\n", str(sv.get("note") or ""))))
            desc = re.sub(r"\n\s*\n+", "\n", desc).strip()[:240] or cat
            row = rows.get(sid)
            if row and not row["smm_auto"]:
                c.execute("UPDATE products SET smm_cost=?, category=CASE WHEN category='' THEN ? ELSE category END WHERE id=?",
                          (cost, cat, row["id"]))
                updated += 1
            elif row:
                c.execute("UPDATE products SET name=?, category=?, description=?, platform=?, kind=?, price=?, smm_cost=?, min_qty=?, max_qty=?,"
                          " smm_type=?, unit=?, speed=?, speed_min=?, refill=?, active=1 WHERE id=?",
                          (name, cat, desc, plat, kind, price, cost, mn, max(mn, min(mx, 10**7)), "komen" if komen else "quantity", unit,
                           speed, spd, refill, row["id"]))
                updated += 1
            else:
                c.execute("INSERT INTO products(name,platform,kind,description,price,price_per,unit,min_qty,max_qty,step,stock,active,created_at,"
                          "smm_service_id,smm_type,smm_cost,category,smm_auto,speed,speed_min,refill) VALUES(?,?,?,?,?,1000,?,?,?,1,?,1,?,?,?,?,?,1,?,?,?)",
                          (name, plat, kind, desc, price, unit, mn, max(mn, min(mx, 10**7)), 10**6 if komen else 10**9, now_iso(), sid,
                           "komen" if komen else "quantity", cost, cat, speed, spd, refill))
                added += 1
        for sid, row in rows.items():
            if row["smm_auto"] and sid not in seen:
                hidden += c.execute("UPDATE products SET active=0 WHERE id=? AND active=1", (row["id"],)).rowcount
        result = {"total": len(seen), "added": added, "updated": updated, "hidden": hidden, "markup": markup, "at": now_iso()}
        set_setting(c, "smm_catalog_at", result["at"])
        set_setting(c, "smm_catalog_result", json.dumps(result))
    return result


def h_smm_catalog_sync(req):
    return smm_sync_catalog()


NOLOCK = {
    ("POST", "/api/admin/smm/test"): h_smm_test,
    ("POST", "/api/admin/smm/services"): h_smm_services,
    ("POST", "/api/admin/smm/reprice"): h_smm_reprice,
    ("POST", "/api/admin/smm/forward"): h_smm_forward,
    ("POST", "/api/admin/smm/check"): h_smm_check,
    ("POST", "/api/admin/smm/balance/refresh"): h_smm_balance_refresh,
    ("POST", "/api/order/track"): h_order_track,
    ("POST", "/api/pay/create"): h_pay_create,
    ("POST", "/api/pay/status"): h_pay_status,
    ("POST", "/api/payment/midtrans"): h_pay_notify,
    ("POST", "/api/admin/smm/catalog/sync"): h_smm_catalog_sync,
}
PUBLIC_NOLOCK = {"/api/order/track", "/api/pay/create", "/api/pay/status", "/api/payment/midtrans"}

ROUTES = {
    ("GET", "/api/products"): (h_products, False),
    ("GET", "/api/catalog"): (h_catalog, False),
    ("GET", "/api/catalog/items"): (h_catalog_items, False),
    ("GET", "/api/settings"): (h_settings, False),
    ("GET", "/api/stats"): (h_public_stats, False),
    ("POST", "/api/order"): (h_order, False),
    ("POST", "/api/login"): (h_login, False),
    ("POST", "/api/logout"): (h_logout, False),
    ("GET", "/api/me"): (h_me, False),
    ("GET", "/api/admin/stats"): (h_admin_stats, True),
    ("GET", "/api/admin/orders"): (h_admin_orders, True),
    ("POST", "/api/admin/orders/status"): (h_admin_order_status, True),
    ("GET", "/api/admin/products"): (h_admin_products, True),
    ("POST", "/api/admin/products"): (h_admin_product_save, True),
    ("GET", "/api/admin/settings"): (h_admin_settings_get, True),
    ("POST", "/api/admin/settings"): (h_admin_settings_save, True),
    ("POST", "/api/admin/password"): (h_admin_password, True),
    ("GET", "/api/admin/export"): (h_admin_export, True),
    ("GET", "/api/content"): (h_public_content, False),
    ("GET", "/api/admin/content"): (h_content, True),
    ("POST", "/api/admin/gallery"): (h_admin_gallery_save, True),
    ("POST", "/api/review"): (h_review_submit, False),
    ("POST", "/api/order/proof"): (h_order_proof, False),
    ("GET", "/api/admin/reviews"): (h_admin_reviews, True),
    ("POST", "/api/admin/reviews/status"): (h_admin_review_status, True),
    ("POST", "/api/admin/reviews/delete"): (h_admin_review_delete, True),
    ("GET", "/api/promos/active"): (h_public_promos, False),
    ("GET", "/api/admin/smm/config"): (h_smm_config_get, True),
    ("GET", "/api/admin/smm/balance"): (h_smm_balance, True),
    ("GET", "/api/admin/gateway"): (h_admin_gateway, True),
    ("POST", "/api/admin/smm/config"): (h_smm_config_save, True),
    ("POST", "/api/admin/smm/import"): (h_smm_import, True),
    ("GET", "/api/qris-image"): (h_qris_image, False),
    ("POST", "/api/admin/content"): (h_admin_content_save, True),
    ("POST", "/api/admin/qris"): (h_admin_qris_upload, True),
    ("POST", "/api/admin/testi-image"): (h_admin_testi_upload, True),
    ("POST", "/api/admin/qris/delete"): (h_admin_qris_delete, True),
    ("GET", "/api/admin/revenue"): (h_admin_revenue, True),
    ("POST", "/api/promo/check"): (h_promo_check, False),
    ("GET", "/api/admin/promos"): (h_admin_promos, True),
    ("POST", "/api/admin/promos"): (h_admin_promo_save, True),
    ("POST", "/api/admin/promos/delete"): (h_admin_promo_delete, True),
    ("GET", "/api/admin/notify"): (h_admin_notify, True),
    ("GET", "/api/admin/top-products"): (h_admin_top_products, True),
}
DELETE_RE = re.compile(r"^/api/admin/products/(\d+)/delete$")


def json_response(status, data, extra=None):
    body = json.dumps(data, ensure_ascii=False).encode()
    headers = [("Content-Type", "application/json; charset=utf-8"), ("Cache-Control", "no-store")] + (extra or [])
    return status, headers, body


def handle(method, path, headers, body, ip="?"):
    """Fungsi inti: dipakai http.server di bawah dan adaptor ASGI apa pun."""
    parts = urlsplit(path)
    path = parts.path.rstrip("/") or "/"
    if not path.startswith("/api/"):
        return serve_static(path) if method in ("GET", "HEAD") else json_response(405, {"error": "Metode tidak diizinkan"})
    cookies = dict(p.strip().split("=", 1) for p in headers.get("cookie", "").split(";") if "=" in p)
    req = {"token": cookies.get("akz_session") or None, "ip": ip, "set_cookie": None, "json": {},
           "query": {k: v[0] for k, v in parse_qs(parts.query).items()},
           "secure": headers.get("x-forwarded-proto", "") == "https",
           "host": headers.get("x-forwarded-host") or headers.get("host") or ""}
    ti = TESTI_URL_RE.fullmatch(path)
    if ti:
        return h_testi_image(ti.group(1)) if method in ("GET", "HEAD") else json_response(405, {"error": "Metode tidak diizinkan"})
    m = DELETE_RE.match(path)
    pf = PROOF_RE.match(path) if method in ("GET", "HEAD") else None
    if pf:
        m = None
        route = (lambda c, r: h_admin_proof(c, r, int(pf.group(1))), True)
    else:
        route = ROUTES.get((method, path))
    nolock = NOLOCK.get((method, path))
    if nolock:
        route = (nolock, path not in PUBLIC_NOLOCK)
    if not route and not (m and method == "POST"):
        return json_response(404, {"error": "Endpoint tidak ditemukan"})
    if method == "POST":
        if len(body) > (MAX_BODY if path in ("/api/admin/qris", "/api/admin/testi-image", "/api/review", "/api/order/proof") else MAX_JSON_BODY):
            return json_response(413, {"error": "Body terlalu besar"})
        try:
            data = json.loads(body.decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            return json_response(400, {"error": "Body harus JSON valid"})
        if not isinstance(data, dict):
            return json_response(400, {"error": "Body harus objek JSON"})
        req["json"] = data
    try:
        with _db_lock, db() as c:
            protected = True if m else route[1]
            if protected:
                req["user"] = current_user(c, req)
                if not req["user"]:
                    raise ApiError(401, "Tidak terautentikasi")
            result = None if nolock else h_admin_product_delete(c, req, int(m.group(1))) if m else route[0](c, req)
        if nolock:
            result = nolock(req)
    except ApiError as e:
        return json_response(e.status, {"error": e.message})
    if isinstance(result, RawResponse):
        hdrs = [("Content-Type", result.ctype), ("Cache-Control", "no-store")]
        if result.filename:
            hdrs.append(("Content-Disposition", f'attachment; filename="{result.filename}"'))
        return 200, hdrs, result.body
    extra = [("Set-Cookie", req["set_cookie"])] if req["set_cookie"] else []
    return json_response(200, result, extra)


def serve_static(path):
    rel = STATIC_ROUTES.get(path)
    if rel is None and ASSET_RE.fullmatch(path):
        rel = path.lstrip("/")
    target = (BASE_DIR / rel).resolve() if rel else None
    if not target or not str(target).startswith(str(BASE_DIR)) or not target.is_file() or "data" in target.parts[len(BASE_DIR.parts):]:
        return 404, [("Content-Type", "text/plain; charset=utf-8")], b"404 - Halaman tidak ditemukan"
    ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    if ctype.startswith("text/") or ctype.endswith("svg+xml"):
        ctype += "; charset=utf-8"
    return 200, [("Content-Type", ctype), ("Cache-Control", "no-cache")], target.read_bytes()


class Handler(BaseHTTPRequestHandler):
    server_version = "AkszynStore/1.0"

    def _run(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            status, headers, body = json_response(413, {"error": "Body terlalu besar"})
        else:
            body = self.rfile.read(length) if length else b""
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            status, headers, body = handle(method, self.path, hdrs, body, self.client_address[0])
        self.send_response(status)
        for k, v in headers + [("X-Content-Type-Options", "nosniff"), ("Content-Length", str(len(body)))]:
            self.send_header(k, v)
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        self._run("GET")

    def do_HEAD(self):
        self._run("HEAD")

    def do_POST(self):
        self._run("POST")

    def log_message(self, fmt, *args):
        sys.stderr.write("[%s] %s\n" % (self.log_date_time_string(), fmt % args))


init_db()
start_smm_worker()

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8000))
    print(f"Akszyn Store berjalan di http://localhost:{port}  (admin: http://localhost:{port}/admin)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
