# Akszyn Store: monthly orders / revenue CSV export (/api/admin/export)
import csv
import io
import os
from datetime import datetime, timedelta, timezone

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
WIB = timezone(timedelta(hours=7))
MONTH = datetime.now(WIB).strftime("%Y-%m")
CREATED = {}


def parse(r):
    assert r.content.startswith(b"\xef\xbb\xbf"), "missing UTF-8 BOM"
    return list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))


def monthly_row(rows, month):
    return next((x for x in rows if x and x[0] == month), None)


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    # create TEST orders (one with formula-injection payloads)
    for key, body in {
        "plain": {"product_id": 1, "qty": 1000, "buyer_name": "TEST_Export", "whatsapp": "081200000077",
                  "target": "test_target", "note": "TEST note; with semicolon", "payment_method": "dana"},
        "inject": {"product_id": 1, "qty": 1000, "buyer_name": "=HYPERLINK(\"x\")", "whatsapp": "081200000078",
                   "target": "@evil", "note": "+cmd|calc", "payment_method": "qris"},
    }.items():
        o = requests.post(f"{API}/order", json=body)
        assert o.status_code == 200, o.text
        CREATED[key] = o.json()["code"]
    orders = s.get(f"{API}/admin/orders").json()
    CREATED["ids"] = {o["code"]: o["id"] for o in orders if o["code"] in CREATED.values()}
    yield s
    c = requests.Session()
    c.post(f"{API}/login", json=ADMIN)
    for oid in CREATED["ids"].values():
        c.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})


class TestExportAuth:
    def test_no_cookie_401(self):
        r = requests.get(f"{API}/admin/export?type=orders&month={MONTH}")
        assert r.status_code == 401
        assert "error" in r.json()


class TestExportValidation:
    @pytest.mark.parametrize("q", ["type=orders&month=2026-13", "type=orders&month=", "type=orders",
                                   "type=orders&month=2026-1", "type=orders&month=abcd-ef"])
    def test_bad_month_400(self, admin, q):
        r = admin.get(f"{API}/admin/export?{q}")
        assert r.status_code == 400
        assert r.headers["content-type"].startswith("application/json")
        assert "error" in r.json()

    def test_bad_type_400(self, admin):
        r = admin.get(f"{API}/admin/export?type=foo&month={MONTH}")
        assert r.status_code == 400 and "error" in r.json()


class TestExportOrders:
    def test_orders_csv(self, admin):
        r = admin.get(f"{API}/admin/export?type=orders&month={MONTH}")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert f'filename="akszyn-pesanan-{MONTH}.csv"' in r.headers["content-disposition"]
        assert r.headers["content-disposition"].startswith("attachment")
        rows = parse(r)
        assert rows[0][0] == "No. Transaksi" and len(rows[0]) == 16 and rows[0][15] == "Bukti Transfer" and rows[0][11:14] == ["Subtotal (Rp)", "Diskon (Rp)", "Kode Promo"]
        codes = [x[0] for x in rows[1:] if x]
        assert CREATED["plain"] in codes and CREATED["inject"] in codes
        data = [x for x in rows[1:] if x and x[0].startswith("AKZ-")]
        assert all(x[1].startswith(MONTH) for x in data)
        footer = {x[0]: x[1] for x in rows if len(x) == 2}
        assert int(footer["Jumlah pesanan"]) == len(data)
        assert int(footer["Total nilai pesanan (Rp)"]) == sum(int(x[14]) for x in data)
        paid = sum(int(x[14]) for x in data if x[10] in ("Dibayar", "Diproses", "Selesai"))
        assert int(footer["Pendapatan (dibayar/diproses/selesai) (Rp)"]) == paid
        plain = next(x for x in data if x[0] == CREATED["plain"])
        assert plain[3] == "6281200000077" and plain[8] == "TEST note; with semicolon"
        assert plain[9] == "DANA" and plain[10] == "Menunggu pembayaran" and plain[11] == "15000" and plain[14] == "15000"

    def test_formula_injection_escaped(self, admin):
        rows = parse(admin.get(f"{API}/admin/export?type=orders&month={MONTH}"))
        inj = next(x for x in rows if x and x[0] == CREATED["inject"])
        assert inj[2] == "'=HYPERLINK(\"x\")"
        assert inj[7] == "'@evil"
        assert inj[8] == "'+cmd|calc"

    def test_other_month_excludes(self, admin):
        rows = parse(admin.get(f"{API}/admin/export?type=orders&month=2020-01"))
        assert CREATED["plain"] not in [x[0] for x in rows if x]
        footer = {x[0]: x[1] for x in rows if len(x) == 2}
        assert footer["Jumlah pesanan"] == "0"


class TestExportMonthly:
    def test_monthly_and_revenue_update(self, admin):
        r = admin.get(f"{API}/admin/export?type=monthly")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        assert 'filename="akszyn-ringkasan-bulanan-' in r.headers["content-disposition"]
        rows = parse(r)
        assert rows[0][0] == "Bulan" and len(rows[0]) == 8
        before = monthly_row(rows, MONTH)
        assert before is not None
        # sum of monthly revenue == total row
        body = [x for x in rows[1:] if x and len(x) == 8]
        total = next(x for x in rows if x and x[0] == "Total pendapatan (Rp)")
        assert int(total[1]) == sum(int(x[6]) for x in body)
        # mark plain test order paid -> revenue +15000, paid count +1, menunggu -1
        oid = CREATED["ids"][CREATED["plain"]]
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"}).status_code == 200
        after = monthly_row(parse(admin.get(f"{API}/admin/export?type=monthly")), MONTH)
        assert int(after[6]) == int(before[6]) + 15000
        assert int(after[2]) == int(before[2]) + 1
        assert int(after[4]) == int(before[4]) - 1
        assert int(after[7]) == int(after[6]) // int(after[2])
        # admin stats revenue consistent
        orders_rows = parse(admin.get(f"{API}/admin/export?type=orders&month={MONTH}"))
        footer = {x[0]: x[1] for x in orders_rows if len(x) == 2}
        assert int(footer["Pendapatan (dibayar/diproses/selesai) (Rp)"]) == int(after[6])
