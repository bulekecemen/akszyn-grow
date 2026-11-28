#!/usr/bin/env python3
"""Akszyn Store backend - hanya modul standar Python (http.server + sqlite3)."""
import base64
import csv
import hashlib
import io
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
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
STATIC_ROUTES = {"/": "index.html", "/index.html": "index.html", "/admin": "admin.html", "/admin.html": "admin.html"}
_db_lock = threading.Lock()
_login_attempts = {}
_order_attempts = {}
_promo_attempts = {}
_review_attempts = {}
_proof_attempts = {}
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

def h_products(c, req):
    expire_unpaid(c)
    rows = c.execute("SELECT * FROM products WHERE active=1 ORDER BY id").fetchall()
    return [product_dict(r) for r in rows]


def h_settings(c, req):
    return get_settings(c)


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
    name = require_str(b, "buyer_name", 2, 60, "Nama")
    wa = normalize_wa(b.get("whatsapp") if isinstance(b.get("whatsapp"), str) else "")
    target = require_str(b, "target", 1, 150, "Tujuan akun")
    note = b.get("note") or ""
    if not isinstance(note, str) or len(note) > 300:
        raise ApiError(400, "Catatan maksimal 300 karakter")
    settings = get_settings(c)
    methods = {m["id"]: m for m in settings["payments"]}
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
        "payment_method,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (code, pid, p["name"], qty, p["unit"], subtotal, discount, promo_code, total, name, wa, target, note.strip(), pm,
         "menunggu_pembayaran", ts, ts))
    return {"ok": True, "code": code, "total": total, "subtotal": subtotal, "discount": discount, "promo_code": promo_code,
            "status": "menunggu_pembayaran", "product_name": p["name"],
            "qty": qty, "unit": p["unit"], "payment": methods[pm], "wa_number": settings["wa_number"], "created_at": ts}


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
    rows = c.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 500").fetchall()
    return [{k: r[k] for k in r.keys()} for r in rows]


def h_admin_order_status(c, req):
    b = req["json"]
    oid = require_int(b, "id", 1, 10**12, "ID pesanan")
    status = b.get("status")
    if status not in STATUSES:
        raise ApiError(400, "Status tidak valid")
    o = c.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
    if not o:
        raise ApiError(404, "Pesanan tidak ditemukan")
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
    return {"ok": True, "id": oid, "status": status}


def h_admin_products(c, req):
    rows = c.execute("SELECT * FROM products ORDER BY active DESC, id").fetchall()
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
    data = {k: {"month": k, "revenue": 0, "orders": 0, "paid_orders": 0} for k in keys}
    for o in c.execute("SELECT status,total,created_at FROM orders").fetchall():
        d = data.get(to_wib(o["created_at"]).strftime("%Y-%m"))
        if not d:
            continue
        d["orders"] += 1
        if o["status"] in PAID:
            d["paid_orders"] += 1
            d["revenue"] += o["total"]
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
        for o in c.execute("SELECT status,total,created_at FROM orders").fetchall():
            key = to_wib(o["created_at"]).strftime("%Y-%m")
            m = months.setdefault(key, {"n": 0, "paid_n": 0, "done": 0, "cancel": 0, "pending": 0, "revenue": 0})
            m["n"] += 1
            if o["status"] in PAID:
                m["paid_n"] += 1
                m["revenue"] += o["total"]
            m["done"] += o["status"] == "selesai"
            m["cancel"] += o["status"] == "batal"
            m["pending"] += o["status"] == "menunggu_pembayaran"
        rows = [["Bulan", "Total Pesanan", "Pesanan Dibayar", "Selesai", "Menunggu", "Batal", "Pendapatan (Rp)", "Rata-rata per Pesanan Dibayar (Rp)"]]
        for k in sorted(months, reverse=True):
            m = months[k]
            rows.append([k, m["n"], m["paid_n"], m["done"], m["pending"], m["cancel"], m["revenue"],
                         m["revenue"] // m["paid_n"] if m["paid_n"] else 0])
        rows += [[], ["Total pendapatan (Rp)", sum(m["revenue"] for m in months.values())]]
        return csv_response(rows, f"akszyn-ringkasan-bulanan-{datetime.now(WIB):%Y%m%d}.csv")
    raise ApiError(400, "Jenis laporan tidak valid")


ROUTES = {
    ("GET", "/api/products"): (h_products, False),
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
           "secure": headers.get("x-forwarded-proto", "") == "https"}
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
            result = h_admin_product_delete(c, req, int(m.group(1))) if m else route[0](c, req)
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

if __name__ == "__main__":
    port = int(os.environ.get("PORT") or (sys.argv[1] if len(sys.argv) > 1 else 8000))
    print(f"Akszyn Store berjalan di http://localhost:{port}  (admin: http://localhost:{port}/admin)")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
