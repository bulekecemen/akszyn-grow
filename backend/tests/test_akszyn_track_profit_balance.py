# Akszyn Store iteration 7: Lacak Pesanan (/api/order/track), order cost + profit (revenue/export),
# SMM balance warning (/api/admin/smm/balance). SAFE: never touches SMM keys, never links real service ids.
import csv
import io
import os
import sqlite3
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = BASE_URL + "/api"
ADMIN = {"username": "admin", "password": "admin123"}
DB = "/app/akszyn/data/toko.db"
CREATED = {"products": [], "orders": []}
WA = "081200000777"
ST = {}


def db_q(sql, args=()):
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    r = con.execute(sql, args).fetchall()
    con.commit()
    con.close()
    return r


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    yield s
    for oid in CREATED["orders"]:
        db_q("DELETE FROM orders WHERE id=?", (oid,))
    for pid in CREATED["products"]:
        db_q("DELETE FROM products WHERE id=?", (pid,))


def mk_order(s, pid, qty=100):
    r = requests.post(f"{API}/order", json={"product_id": pid, "qty": qty, "buyer_name": "TEST_Track", "whatsapp": WA,
                                           "target": "@test_track", "note": "", "payment_method": "qris"})
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    oid = db_q("SELECT id FROM orders WHERE code=?", (code,))[0]["id"]
    CREATED["orders"].append(oid)
    return code, oid


# --- setup product with cost
def test_setup_product(admin):
    r = admin.post(f"{API}/admin/products", json={
        "name": "TEST_Profit Produk", "platform": "tiktok", "kind": "followers", "description": "t", "price": 15000,
        "price_per": 1000, "unit": "followers", "min_qty": 10, "max_qty": 5000, "step": 1, "stock": 100000,
        "smm_service_id": "", "smm_type": "quantity", "smm_cost": 10000})
    assert r.status_code == 200, r.text
    pid = r.json().get("id") or db_q("SELECT id FROM products WHERE name='TEST_Profit Produk' ORDER BY id DESC")[0]["id"]
    CREATED["products"].append(pid)
    ST["pid"] = pid


# --- order cost stored = smm_cost*qty/1000
def test_order_cost_stored(admin):
    code, oid = mk_order(admin, ST["pid"], 250)
    ST["a"] = (code, oid)
    row = db_q("SELECT cost,total FROM orders WHERE id=?", (oid,))[0]
    assert row["cost"] == 2500 and row["total"] == 3750


# --- track: pending order
def test_track_pending():
    code, _ = ST["a"]
    r = requests.post(f"{API}/order/track", json={"code": code.lower(), "whatsapp": "+62 812-0000-0777"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "menunggu_pembayaran" and d["steps"] == ["menunggu_pembayaran", "dibayar", "diproses", "selesai"]
    assert d["progress"] is None and d["qty"] == 250
    for k in ("cost", "smm_cost", "whatsapp", "buyer_name", "smm_order_id", "id", "note"):
        assert k not in d, k


def test_track_wrong_wa_and_code():
    code, _ = ST["a"]
    r = requests.post(f"{API}/order/track", json={"code": code, "whatsapp": "081299999999"})
    assert r.status_code == 404 and "tidak ditemukan" in r.json()["error"]
    r = requests.post(f"{API}/order/track", json={"code": "AKZ-000000-ABCDEF", "whatsapp": WA})
    assert r.status_code == 404
    r = requests.post(f"{API}/order/track", json={"code": "XYZ", "whatsapp": WA})
    assert r.status_code == 400 and "Format" in r.json()["error"]


# --- revenue: unpaid doesn't count; selesai counts profit
def test_revenue_profit(admin):
    def cur():
        rows = admin.get(f"{API}/admin/revenue").json()
        return rows[-1]
    before = cur()
    assert {"revenue", "cost", "profit"} <= set(before)
    _, oid = ST["a"]
    r = admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "selesai"})
    assert r.status_code == 200 and r.json()["smm_queued"] is False
    after = cur()
    assert after["revenue"] - before["revenue"] == 3750
    assert after["cost"] - before["cost"] == 2500
    assert after["profit"] - before["profit"] == 1250
    assert after["profit"] == after["revenue"] - after["cost"]


def test_track_selesai():
    code, _ = ST["a"]
    d = requests.post(f"{API}/order/track", json={"code": code, "whatsapp": WA}).json()
    assert d["status"] == "selesai" and d["progress"] == 100 and d["delivered"] == 250


def test_track_batal_and_diproses(admin):
    code, oid = mk_order(admin, ST["pid"], 100)
    ST["b"] = (code, oid)
    admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})
    d = requests.post(f"{API}/order/track", json={"code": code, "whatsapp": WA}).json()
    assert d["status"] == "batal"
    code2, oid2 = mk_order(admin, ST["pid"], 100)
    ST["c"] = (code2, oid2)
    admin.post(f"{API}/admin/orders/status", json={"id": oid2, "status": "diproses"})
    d = requests.post(f"{API}/order/track", json={"code": code2, "whatsapp": WA}).json()
    assert d["status"] == "diproses" and d["progress"] is None and d["in_panel"] is False


def test_revenue_batal_excluded_diproses_included(admin):
    rows = admin.get(f"{API}/admin/revenue").json()
    m = rows[-1]
    paid = db_q("SELECT COALESCE(SUM(total),0) t, COALESCE(SUM(cost),0) c FROM orders WHERE status IN ('dibayar','diproses','selesai') "
                "AND strftime('%Y-%m', datetime(created_at,'+7 hours'))=?", (m["month"],))[0]
    assert m["revenue"] == paid["t"] and m["cost"] == paid["c"]


# --- export monthly
def test_export_monthly(admin):
    r = admin.get(f"{API}/admin/export", params={"type": "monthly"})
    assert r.status_code == 200
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    hdr = rows[0][0].split(";") if len(rows[0]) == 1 else rows[0]
    assert "Modal Panel (Rp)" in hdr and "Laba Bersih (Rp)" in hdr
    ST["csv"] = rows


# --- balance endpoint
def test_balance_get(admin):
    r = admin.get(f"{API}/admin/smm/balance")
    assert r.status_code == 200
    d = r.json()
    for k in ("configured", "balance", "checked_at", "threshold", "pending_cost", "pending_orders", "failed_saldo", "level"):
        assert k in d
    assert d["level"] in ("unknown", "ok", "low", "critical")
    ST["bal"] = d


def test_balance_levels_low_ok(admin):
    """Temporarily overrides cached smm_balance to exercise low/ok, then refreshes from panel to restore."""
    orig_bal = db_q("SELECT value FROM settings WHERE key='smm_balance'")
    orig_v = orig_bal[0]["value"] if orig_bal else ""
    try:
        db_q("UPDATE settings SET value='30000' WHERE key='smm_balance'")
        d = admin.get(f"{API}/admin/smm/balance").json()
        if d["pending_cost"] > 30000 or d["failed_saldo"]:
            pytest.skip("pending/failed orders force critical")
        assert d["threshold"] == 50000 and d["level"] == "low", d
        cfg = admin.get(f"{API}/admin/smm/config").json()
        cfg2 = dict(cfg, balance_min=10000)
        r = admin.post(f"{API}/admin/smm/config", json=cfg2)
        assert r.status_code == 200 and r.json()["balance_min"] == 10000
        assert r.json()["api_key"] == cfg["api_key"]
        assert admin.get(f"{API}/admin/smm/balance").json()["level"] == "ok"
        db_q("UPDATE settings SET value='0' WHERE key='smm_balance'")
        assert admin.get(f"{API}/admin/smm/balance").json()["level"] == "critical"
    finally:
        cfg = admin.get(f"{API}/admin/smm/config").json()
        admin.post(f"{API}/admin/smm/config", json=dict(cfg, balance_min=50000))
        db_q("UPDATE settings SET value=? WHERE key='smm_balance'", (orig_v,))
    assert admin.get(f"{API}/admin/smm/config").json()["balance_min"] == 50000


def test_balance_invalid_min(admin):
    cfg = admin.get(f"{API}/admin/smm/config").json()
    r = admin.post(f"{API}/admin/smm/config", json=dict(cfg, balance_min=-5))
    assert r.status_code == 400
    assert admin.get(f"{API}/admin/smm/config").json()["balance_min"] == 50000


def test_balance_refresh(admin):
    r = admin.post(f"{API}/admin/smm/balance/refresh")
    assert r.status_code in (200, 424, 400), r.text
    if r.status_code == 200:
        assert isinstance(r.json()["balance"], int) and r.json()["checked_at"]
    ST["refresh"] = (r.status_code, r.text[:200])


def test_unauth():
    assert requests.get(f"{API}/admin/smm/balance").status_code == 401
    assert requests.post(f"{API}/admin/smm/balance/refresh").status_code == 401
    assert requests.get(f"{API}/admin/revenue").status_code == 401


def test_lacak_page():
    r = requests.get(f"{BASE_URL}/lacak")
    assert r.status_code == 200 and 'data-testid="track-form"' in r.text


def test_track_rate_limit():
    codes = []
    for _ in range(45):
        codes.append(requests.post(f"{API}/order/track", json={"code": "AKZ-000000-ABCDEF", "whatsapp": WA}).status_code)
    assert 429 in codes, codes
