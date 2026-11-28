# Akszyn Store iteration 3: promo codes, order notifications, top products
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


def login():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return s


@pytest.fixture(scope="module")
def admin():
    return login()


@pytest.fixture(scope="module")
def tracker():
    data = {"orders": [], "promos": []}
    yield data
    s = login()
    for oid in data["orders"]:
        s.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})
    for pid in data["promos"]:
        s.post(f"{API}/admin/promos/delete", json={"id": pid})


def order_body(**kw):
    b = {"product_id": 1, "qty": 2000, "buyer_name": "TEST_Promo Buyer", "whatsapp": "081200000001",
         "target": "@test_promo", "note": "", "payment_method": "qris"}
    b.update(kw)
    return b


def hemat(admin):
    return next(p for p in admin.get(f"{API}/admin/promos").json() if p["code"] == "HEMAT10")


def create_promo(admin, tracker, **kw):
    body = {"code": "TEST_X", "description": "TEST", "type": "percent", "value": 10, "min_total": 0,
            "max_discount": 0, "quota": 0, "expires": "", "active": True}
    body.update(kw)
    r = admin.post(f"{API}/admin/promos", json=body)
    assert r.status_code == 200, r.text
    tracker["promos"].append(r.json()["id"])
    return r.json()


# ---- auth guard ----
class TestGuard:
    @pytest.mark.parametrize("method,path", [("GET", "/admin/promos"), ("POST", "/admin/promos"),
                                             ("POST", "/admin/promos/delete"), ("GET", "/admin/notify?after=1"),
                                             ("GET", "/admin/top-products")])
    def test_401(self, method, path):
        r = requests.request(method, f"{API}{path}", json={})
        assert r.status_code == 401


# ---- promo check ----
class TestPromoCheck:
    def test_hemat10_valid(self):
        r = requests.post(f"{API}/promo/check", json={"code": "hemat10", "product_id": 1, "qty": 2000})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["code"] == "HEMAT10" and d["subtotal"] == 30000 and d["discount"] == 3000 and d["total"] == 27000

    def test_below_min(self):
        r = requests.post(f"{API}/promo/check", json={"code": "HEMAT10", "product_id": 1, "qty": 1000})
        assert r.status_code == 400 and "Minimal" in r.json()["error"]

    def test_unknown(self):
        r = requests.post(f"{API}/promo/check", json={"code": "NOPE999", "product_id": 1, "qty": 2000})
        assert r.status_code == 400

    def test_expired_inactive_quota(self, admin, tracker):
        yesterday = (datetime.now(WIB) - timedelta(days=1)).strftime("%Y-%m-%d")
        create_promo(admin, tracker, code="TEST_EXP", expires=yesterday)
        create_promo(admin, tracker, code="TEST_OFF", active=False)
        q = create_promo(admin, tracker, code="TEST_QTA", quota=1)
        create_promo(admin, tracker, code="TEST_FIX", type="fixed", value=50000)
        for code, msg in (("TEST_EXP", "kedaluwarsa"), ("TEST_OFF", "tidak"), ):
            r = requests.post(f"{API}/promo/check", json={"code": code, "product_id": 1, "qty": 2000})
            assert r.status_code == 400 and msg in r.json()["error"], (code, r.text)
        # quota full: set used via an order then check
        r = requests.post(f"{API}/order", json=order_body(promo_code="TEST_QTA", qty=1000))
        assert r.status_code == 200, r.text
        tracker["orders"].append(next(o["id"] for o in admin.get(f"{API}/admin/orders").json() if o["code"] == r.json()["code"]))
        r = requests.post(f"{API}/promo/check", json={"code": "TEST_QTA", "product_id": 1, "qty": 2000})
        assert r.status_code == 400 and "Kuota" in r.json()["error"]
        # fixed discount capped at subtotal
        r = requests.post(f"{API}/promo/check", json={"code": "TEST_FIX", "product_id": 1, "qty": 2000})
        assert r.status_code == 200 and r.json()["discount"] == 30000 and r.json()["total"] == 0

    def test_duplicate_code(self, admin, tracker):
        r = admin.post(f"{API}/admin/promos", json={"code": "HEMAT10", "type": "percent", "value": 5,
                                                   "min_total": 0, "max_discount": 0, "quota": 0})
        assert r.status_code == 400 and "dipakai" in r.json()["error"]

    def test_bad_values(self, admin):
        r = admin.post(f"{API}/admin/promos", json={"code": "TEST_BAD", "type": "percent", "value": 150,
                                                   "min_total": 0, "max_discount": 0, "quota": 0})
        assert r.status_code == 400


# ---- order with promo ----
class TestOrderPromo:
    def test_order_applies_and_cancel_restores(self, admin, tracker):
        used0 = hemat(admin)["used"]
        r = requests.post(f"{API}/order", json=order_body(promo_code="HEMAT10"))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["subtotal"] == 30000 and d["discount"] == 3000 and d["total"] == 27000 and d["promo_code"] == "HEMAT10"
        o = next(o for o in admin.get(f"{API}/admin/orders").json() if o["code"] == d["code"])
        tracker["orders"].append(o["id"])
        assert o["discount"] == 3000 and o["total"] == 27000
        assert hemat(admin)["used"] == used0 + 1
        assert admin.post(f"{API}/admin/orders/status", json={"id": o["id"], "status": "batal"}).status_code == 200
        assert hemat(admin)["used"] == used0
        # un-cancel increments again, re-cancel decrements
        admin.post(f"{API}/admin/orders/status", json={"id": o["id"], "status": "dibayar"})
        assert hemat(admin)["used"] == used0 + 1
        admin.post(f"{API}/admin/orders/status", json={"id": o["id"], "status": "batal"})
        assert hemat(admin)["used"] == used0

    def test_order_invalid_promo(self, admin):
        used0 = hemat(admin)["used"]
        r = requests.post(f"{API}/order", json=order_body(promo_code="HEMAT10", qty=1000))
        assert r.status_code == 400
        r = requests.post(f"{API}/order", json=order_body(promo_code="ZZZ_NONE"))
        assert r.status_code == 400
        assert hemat(admin)["used"] == used0


# ---- notifications + top products ----
class TestNotifyTop:
    def test_notify_and_top(self, admin, tracker):
        latest = admin.get(f"{API}/admin/notify?after=0&init=1").json()
        assert latest["new"] == [] and isinstance(latest["latest_id"], int)
        assert admin.get(f"{API}/admin/notify?after=abc").status_code == 400
        top0 = {t["product_id"]: t for t in admin.get(f"{API}/admin/top-products?days=30").json()}
        r = requests.post(f"{API}/order", json=order_body(product_id=4, qty=1000, buyer_name="TEST_Notify"))
        assert r.status_code == 200, r.text
        n = admin.get(f"{API}/admin/notify?after={latest['latest_id']}").json()
        assert n["latest_id"] > latest["latest_id"]
        item = next(o for o in n["new"] if o["code"] == r.json()["code"])
        tracker["orders"].append(item["id"])
        assert item["buyer_name"] == "TEST_Notify" and item["total"] == 18000
        # unpaid not counted
        top1 = {t["product_id"]: t for t in admin.get(f"{API}/admin/top-products?days=30").json()}
        assert top1.get(4, {}).get("revenue", 0) == top0.get(4, {}).get("revenue", 0)
        admin.post(f"{API}/admin/orders/status", json={"id": item["id"], "status": "dibayar"})
        for days in (30, 90, 0):
            top = admin.get(f"{API}/admin/top-products?days={days}")
            assert top.status_code == 200
            rows = top.json()
            t4 = next(t for t in rows if t["product_id"] == 4)
            assert t4["revenue"] >= 18000 and t4["name"] == "Followers TikTok"
            revs = [t["revenue"] for t in rows]
            assert revs == sorted(revs, reverse=True)
        assert admin.get(f"{API}/admin/top-products?days=x").status_code == 400
        admin.post(f"{API}/admin/orders/status", json={"id": item["id"], "status": "batal"})


# ---- promo CRUD ----
class TestPromoCrud:
    def test_edit_toggle_delete(self, admin, tracker):
        p = create_promo(admin, tracker, code="TEST_CRUD", type="fixed", value=5000, min_total=10000)
        r = admin.post(f"{API}/admin/promos", json=dict(p, value=7000, active=False))
        assert r.status_code == 200 and r.json()["value"] == 7000 and r.json()["active"] is False
        got = next(x for x in admin.get(f"{API}/admin/promos").json() if x["id"] == p["id"])
        assert got["value"] == 7000 and got["active"] is False
        assert admin.post(f"{API}/admin/promos/delete", json={"id": p["id"]}).status_code == 200
        assert all(x["id"] != p["id"] for x in admin.get(f"{API}/admin/promos").json())
        assert admin.post(f"{API}/admin/promos/delete", json={"id": p["id"]}).status_code == 404
