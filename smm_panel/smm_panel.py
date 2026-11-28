#!/usr/bin/env python3
"""CLI pengelola panel SMM pusatpanelsmm.com (Bahasa Indonesia).

Semua request: POST multipart/form-data ke API_URL dengan field api_key, secret_key, action.
Keberhasilan dibaca dari "status" di JSON, bukan dari HTTP status code.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    import requests
except ImportError:
    sys.exit("Library 'requests' belum terpasang. Jalankan: pip install requests")

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
ORDERS_PATH = BASE_DIR / "orders.json"
# Catatan: alamat "api.json.php" pada spesifikasi mengembalikan 404; endpoint aktif adalah "api/json.php".
API_URL = os.environ.get("SMM_API_URL") or "https://pusatpanelsmm.com/api/json.php"
TIMEOUT = 30
FINAL_STATUSES = {"success", "partial", "canceled", "cancelled"}
PLACEHOLDER = "ISI_DI_SINI"

DRY_RUN = False  # diubah lewat argumen --dry-run atau menu 8


class ApiError(Exception):
    """Error yang pesannya aman ditampilkan langsung ke pengguna."""


# ---------------------------------------------------------------- konfigurasi

def load_config():
    """Baca config.json; variabel lingkungan SMM_API_KEY / SMM_SECRET_KEY (bila ada) diutamakan."""
    cfg = {}
    if CONFIG_PATH.exists():
        try:
            cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except ValueError:
            raise ApiError("config.json rusak (bukan JSON valid). Salin ulang dari config.example.json.")
    api_key = os.environ.get("SMM_API_KEY") or cfg.get("api_key", "")
    secret_key = os.environ.get("SMM_SECRET_KEY") or cfg.get("secret_key", "")
    if not api_key or not secret_key or PLACEHOLDER in (api_key, secret_key):
        raise ApiError("Kredensial belum diisi. Isi api_key dan secret_key di config.json "
                       "(lihat config.example.json) atau set variabel SMM_API_KEY / SMM_SECRET_KEY.")
    return {"api_key": api_key.strip(), "secret_key": secret_key.strip()}


def mask(value):
    """Tampilkan 8 karakter pertama saja, sisanya disamarkan."""
    return (value[:8] + "...") if value else "(kosong)"


# ---------------------------------------------------------------- inti API

def api_call(action, fields=None, dry_run=False):
    """Kirim request multipart/form-data. Mengembalikan isi 'data' bila status true."""
    cfg = load_config()
    payload = {"api_key": cfg["api_key"], "secret_key": cfg["secret_key"], "action": action}
    payload.update({k: str(v) for k, v in (fields or {}).items()})

    if dry_run:
        print("\n[DRY-RUN] Request TIDAK dikirim. Isi request yang akan dikirim:")
        print(f"  POST {API_URL}  (multipart/form-data)")
        for k, v in payload.items():
            shown = mask(v) if k in ("api_key", "secret_key") else v
            if "\n" in shown:
                shown = "\n      " + shown.replace("\n", "\n      ")
            print(f"  -F {k}={shown}")
        return None

    # files= dengan (None, value) memaksa requests membentuk multipart/form-data berisi text field.
    multipart = {k: (None, v.encode("utf-8")) for k, v in payload.items()}
    try:
        resp = requests.post(API_URL, files=multipart, timeout=TIMEOUT)
    except requests.exceptions.Timeout:
        raise ApiError(f"Koneksi timeout setelah {TIMEOUT} detik. Coba lagi nanti.")
    except requests.exceptions.ConnectionError:
        raise ApiError("Gagal terhubung ke server panel. Periksa koneksi internet kamu.")
    except requests.exceptions.RequestException as e:
        raise ApiError(f"Request gagal: {e}")

    try:
        body = resp.json()
    except ValueError:
        raise ApiError(f"Respon server bukan JSON (HTTP {resp.status_code}). Potongan: {resp.text[:200]!r}")

    if not isinstance(body, dict) or "status" not in body:
        raise ApiError("Format respon tidak dikenal dari server.")
    if body.get("status") is not True:
        data = body.get("data")
        msg = data.get("msg") if isinstance(data, dict) else None
        raise ApiError(msg or "Permintaan ditolak server tanpa pesan.")
    return body.get("data")


def get_profile():
    """action=profile -> dict full_name, username, email, balance."""
    return api_call("profile")


_services_cache = None


def get_services(keyword=None, refresh=False):
    """action=services -> list layanan; opsional filter kata kunci di category & name."""
    global _services_cache
    if _services_cache is None or refresh:
        data = api_call("services")
        if not isinstance(data, list):
            raise ApiError("Data layanan dari server tidak berbentuk daftar.")
        _services_cache = data
    if not keyword:
        return _services_cache
    kws = keyword.lower().split()
    return [s for s in _services_cache
            if all(k in f"{s.get('category', '')} {s.get('name', '')}".lower() for k in kws)]


def find_service(service_id):
    sid = str(service_id).strip()
    for s in get_services():
        if str(s.get("id")) == sid:
            return s
    raise ApiError(f"Layanan dengan ID {sid} tidak ditemukan.")


def order_quantity(service_id, target, quantity, dry_run=False):
    """action=order dengan field service, data, quantity."""
    return api_call("order", {"service": service_id, "data": target, "quantity": quantity}, dry_run)


def order_comments(service_id, target, comments, dry_run=False):
    """action=order dengan field service, data, komen (satu komentar per baris)."""
    komen = "\n".join(c.strip() for c in comments if c.strip())
    return api_call("order", {"service": service_id, "data": target, "komen": komen}, dry_run)


def check_status(order_id):
    """action=status dengan field id."""
    return api_call("status", {"id": order_id})


# ---------------------------------------------------------------- riwayat lokal

def load_orders():
    if not ORDERS_PATH.exists():
        return []
    try:
        return json.loads(ORDERS_PATH.read_text(encoding="utf-8"))
    except ValueError:
        return []


def save_order(entry):
    orders = load_orders()
    orders.append(entry)
    ORDERS_PATH.write_text(json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8")


def update_order_status(order_id, status):
    orders = load_orders()
    changed = False
    for o in orders:
        if str(o.get("order_id")) == str(order_id):
            o["status"] = status
            changed = True
    if changed:
        ORDERS_PATH.write_text(json.dumps(orders, ensure_ascii=False, indent=2), encoding="utf-8")


# ---------------------------------------------------------------- utilitas tampilan

def to_number(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def rupiah(n):
    return "Rp " + f"{n:,.0f}".replace(",", ".")


def cut(text, width):
    text = str(text or "").replace("\n", " ")
    return text if len(text) <= width else text[: width - 1] + "…"


def ask(prompt, required=True):
    while True:
        v = input(prompt).strip()
        if v or not required:
            return v
        print("  ! Field ini wajib diisi.")


def confirm(prompt="Lanjutkan? (Y/N): "):
    while True:
        v = input(prompt).strip().lower()
        if v in ("y", "ya"):
            return True
        if v in ("n", "tidak"):
            return False
        print("  ! Jawab Y atau N.")


def line(char="-", n=110):
    print(char * n)


def print_services(items):
    cols = [("ID", 7), ("Kategori", 28), ("Nama Layanan", 38), ("Min", 7), ("Max", 9), ("Harga", 10), ("Logo/Tipe", 10), ("Kecepatan", 12)]
    line("=")
    print(" ".join(f"{h:<{w}}" for h, w in cols))
    line()
    for s in items:
        row = [s.get("id"), s.get("category"), s.get("name"), s.get("min"), s.get("max"), s.get("price"), s.get("tipe_logo"), s.get("speed")]
        print(" ".join(f"{cut(v, w):<{w}}" for v, (_, w) in zip(row, cols)))
    line("=")
    print(f"Total: {len(items)} layanan")


def print_service_detail(s):
    line("=")
    print(f"ID          : {s.get('id')}")
    print(f"Kategori    : {s.get('category')}")
    print(f"Nama        : {s.get('name')}")
    print(f"Min / Max   : {s.get('min')} / {s.get('max')}")
    print(f"Harga       : {s.get('price')} (diasumsikan per 1.000 unit)")
    print(f"Logo/Tipe   : {s.get('tipe_logo')}   Menu: {s.get('tipe_menu')}")
    print(f"Kecepatan   : {s.get('speed')}")
    print("Catatan     :")
    for ln in str(s.get("note") or "-").splitlines():
        print(f"   {ln}")
    line("=")


def estimate_cost(service, quantity):
    # Asumsi umum panel SMM: price adalah harga per 1.000 unit. Verifikasi ke dokumentasi panel.
    return quantity / 1000 * to_number(service.get("price"))


def show_balance_hint(cost):
    """Bandingkan estimasi biaya dengan saldo (bila profil bisa diambil)."""
    try:
        bal = to_number(get_profile().get("balance"))
    except ApiError:
        return
    print(f"Saldo saat ini     : {rupiah(bal)}")
    if bal < cost:
        print("  ! Peringatan: saldo kemungkinan TIDAK MENCUKUPI untuk order ini.")


def explain_error(msg):
    if "saldo" in msg.lower():
        return f"{msg}. Isi ulang saldo di pusatpanelsmm.com lalu coba lagi (cek saldo lewat menu 1)."
    return msg


# ---------------------------------------------------------------- menu

def menu_profile():
    p = get_profile()
    line("=")
    print(f"Nama lengkap : {p.get('full_name')}")
    print(f"Username     : {p.get('username')}")
    print(f"Email        : {p.get('email')}")
    print(f"Saldo saat ini: {rupiah(to_number(p.get('balance')))}")
    line("=")


def menu_services():
    kw = ask("Kata kunci (kosongkan untuk semua, mis. tiktok / facebook comment): ", required=False)
    items = get_services(kw or None, refresh=True)
    if not items:
        print("Tidak ada layanan yang cocok dengan kata kunci tersebut.")
        return
    limit = 50
    print_services(items[:limit])
    if len(items) > limit:
        print(f"(Menampilkan {limit} pertama dari {len(items)}. Persempit kata kunci untuk hasil lain.)")
    sid = ask("Masukkan ID untuk melihat detail (Enter untuk kembali): ", required=False)
    if sid:
        print_service_detail(find_service(sid))


def menu_order_quantity():
    sid = ask("ID layanan (mis. 52532): ")
    s = find_service(sid)
    print(f"Layanan: {s.get('name')}  | min {s.get('min')} - max {s.get('max')}")
    target = ask("Target (URL / username): ")
    try:
        qty = int(ask("Quantity: "))
    except ValueError:
        raise ApiError("Quantity harus berupa angka bulat.")
    lo, hi = int(to_number(s.get("min"))), int(to_number(s.get("max")))
    if not lo <= qty <= hi:
        raise ApiError(f"Quantity {qty} di luar rentang layanan ({lo} - {hi}).")
    cost = estimate_cost(s, qty)
    line("=")
    print("RINGKASAN ORDER")
    print(f"ID layanan         : {s.get('id')}")
    print(f"Nama               : {s.get('name')}")
    print(f"Target             : {target}")
    print(f"Quantity           : {qty}")
    print(f"Estimasi biaya     : {rupiah(cost)}  (= {qty}/1000 x {s.get('price')})")
    if not DRY_RUN:
        show_balance_hint(cost)
    line("=")
    if not confirm("Kirim order? (Y/N): "):
        print("Order dibatalkan.")
        return
    res = order_quantity(s["id"], target, qty, dry_run=DRY_RUN)
    if res is None:
        return
    print(f"Order berhasil! ID order: {res.get('id')}  | start_count: {res.get('start_count')}")
    save_order({"order_id": str(res.get("id")), "service": str(s["id"]), "service_name": s.get("name"), "target": target,
                "quantity": qty, "status": "Pending", "waktu_order": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})


def read_comments_interactive():
    print("Ketik komentar, satu baris = satu komentar. Akhiri dengan baris kosong.")
    out = []
    while True:
        ln = input(f"  {len(out) + 1}> ")
        if not ln.strip():
            return out
        out.append(ln.strip())


def read_comments_file(path):
    p = Path(path).expanduser()
    if not p.is_absolute() and not p.exists():
        p = BASE_DIR / path
    if not p.is_file():
        raise ApiError(f"File {path} tidak ditemukan.")
    return [ln.strip() for ln in p.read_text(encoding="utf-8").splitlines() if ln.strip()]


def menu_order_comments():
    sid = ask("ID layanan komentar (mis. 52090): ")
    s = find_service(sid)
    print(f"Layanan: {s.get('name')}")
    target = ask("URL foto / postingan Facebook: ")
    src = ask("Sumber komentar: [1] ketik manual  [2] dari file .txt : ")
    comments = read_comments_interactive() if src == "1" else read_comments_file(ask("Path file (mis. comments.txt): ")) if src == "2" else None
    if comments is None:
        raise ApiError("Pilihan sumber komentar tidak valid.")
    if not comments:
        raise ApiError("Tidak ada komentar yang diisi.")
    lo, hi = int(to_number(s.get("min"))), int(to_number(s.get("max")))
    if lo and hi and not lo <= len(comments) <= hi:
        print(f"  ! Peringatan: jumlah komentar {len(comments)} di luar min/max layanan ({lo} - {hi}).")
    line("=")
    print(f"Jumlah komentar    : {len(comments)}")
    print("Contoh (maks 5)    :")
    for c in comments[:5]:
        print(f"   - {c}")
    if len(comments) > 5:
        print(f"   ... dan {len(comments) - 5} lainnya")
    print(f"Estimasi biaya     : {rupiah(estimate_cost(s, len(comments)))}  (asumsi harga per 1.000 komentar)")
    line("=")
    if not confirm("Kirim order komentar? (Y/N): "):
        print("Order dibatalkan.")
        return
    res = order_comments(s["id"], target, comments, dry_run=DRY_RUN)
    if res is None:
        return
    print(f"Order berhasil! ID order: {res.get('id')}  | start_count: {res.get('start_count')}")
    save_order({"order_id": str(res.get("id")), "service": str(s["id"]), "service_name": s.get("name"), "target": target,
                "jumlah_komentar": len(comments), "status": "Pending", "waktu_order": datetime.now().strftime("%Y-%m-%d %H:%M:%S")})


def print_status(st):
    print(f"[{datetime.now():%H:%M:%S}] ID {st.get('id')} | Status: {st.get('status')} | "
          f"start_count: {st.get('start_count')} | remains: {st.get('remains')}")


def menu_status_once():
    oid = ask("ID order: ")
    st = check_status(oid)
    print_status(st)
    update_order_status(oid, st.get("status"))


def menu_status_poll():
    oid = ask("ID order: ")
    interval = int(to_number(ask("Interval cek (detik, default 30): ", required=False) or 30)) or 30
    max_min = to_number(ask("Batas waktu maksimal (menit, default 60): ", required=False) or 60) or 60
    deadline = time.time() + max_min * 60
    print("Memantau status... tekan Ctrl+C untuk berhenti.")
    try:
        while True:
            try:
                st = check_status(oid)
                print_status(st)
                update_order_status(oid, st.get("status"))
                if str(st.get("status", "")).lower() in FINAL_STATUSES:
                    print(f"Order mencapai status akhir: {st.get('status')}")
                    return
            except ApiError as e:
                print(f"  ! {e} (akan dicoba lagi)")
            if time.time() + interval > deadline:
                print("Batas waktu pemantauan tercapai, pemantauan dihentikan.")
                return
            time.sleep(interval)
    except KeyboardInterrupt:
        print("\nPemantauan dihentikan oleh pengguna.")


def menu_history():
    orders = load_orders()
    if not orders:
        print("Belum ada riwayat order.")
        return
    line("=")
    print(f"{'Waktu':<20} {'ID Order':<10} {'Layanan':<8} {'Jumlah':<14} {'Status':<11} Target")
    line()
    for o in orders[-50:]:
        jumlah = f"{o['quantity']} unit" if "quantity" in o else f"{o.get('jumlah_komentar', 0)} komen"
        print(f"{o.get('waktu_order', ''):<20} {o.get('order_id', ''):<10} {o.get('service', ''):<8} {jumlah:<14} "
              f"{str(o.get('status', '')):<11} {cut(o.get('target'), 40)}")
    line("=")


def menu_toggle_dry_run():
    global DRY_RUN
    DRY_RUN = not DRY_RUN
    print(f"Mode dry-run sekarang: {'AKTIF (order tidak dikirim)' if DRY_RUN else 'NONAKTIF (order sungguhan)'}")


MENU = [
    ("1", "Cek profil & saldo", menu_profile),
    ("2", "Lihat / cari daftar layanan", menu_services),
    ("3", "Order layanan kuota (quantity)", menu_order_quantity),
    ("4", "Order komentar Facebook (komen)", menu_order_comments),
    ("5", "Cek status order (sekali cek)", menu_status_once),
    ("6", "Pantau status order (polling otomatis)", menu_status_poll),
    ("7", "Riwayat order lokal", menu_history),
    ("8", "Aktif/nonaktifkan mode dry-run", menu_toggle_dry_run),
]


def main():
    global DRY_RUN
    parser = argparse.ArgumentParser(description="CLI panel SMM pusatpanelsmm.com")
    parser.add_argument("--dry-run", action="store_true", help="tampilkan request order tanpa mengirimnya")
    DRY_RUN = parser.parse_args().dry_run
    try:
        cfg = load_config()
        print(f"Kredensial dimuat. api_key: {mask(cfg['api_key'])}  secret_key: {mask(cfg['secret_key'])}")
    except ApiError as e:
        print(f"! {e}")
    while True:
        print("\n===== PANEL SMM pusatpanelsmm.com =====" + ("  [DRY-RUN]" if DRY_RUN else ""))
        for key, label, _ in MENU:
            print(f" {key}. {label}")
        print(" 0. Keluar")
        choice = input("Pilih menu: ").strip()
        if choice == "0":
            print("Sampai jumpa!")
            return
        action = next((fn for k, _, fn in MENU if k == choice), None)
        if not action:
            print("Pilihan tidak dikenal.")
            continue
        try:
            action()
        except ApiError as e:
            print(f"  ! Gagal: {explain_error(str(e))}")
        except KeyboardInterrupt:
            print("\nDibatalkan.")
        except EOFError:
            print("\nInput berakhir.")
            return


if __name__ == "__main__":
    main()
