# Akszyn Store iteration 8: full panel catalog (/api/catalog, /api/catalog/items), manual-only /api/products,
# admin product search, Midtrans gateway (disabled) endpoints, pay create/status, notify signature, auth guards.
# SAFE: never touches SMM keys, never calls catalog sync, orders only on manual product id 1 -> set to batal -> deleted by id.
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
WA = "081200000888"
CREATED_ORDERS = []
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
    for oid in CREATED_ORDERS:
        s.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})
        db_q("DELETE FROM orders WHERE id=? AND buyer_name LIKE 'TEST_%'", (oid,))


# --- public catalog ---
class TestCatalog:
    def test_catalog_summary(self):
        d = requests.get(f"{API}/catalog").json()
        assert d["total"] == sum(p["n"] for p in d["platforms"])
        assert d["total"] > 3000
        assert any(p["k"] == "instagram" for p in d["platforms"])
        c = d["categories"][0]
        assert {"name", "platform", "n", "min_price"} <= set(c)

    def test_items_hidden_fields_and_paging(self):
        d = requests.get(f"{API}/catalog/items", params={"limit": 24}).json()
        assert d["total"] > 3000 and len(d["items"]) == 24
        for it in d["items"]:
            for k in ("smm_service_id", "smm_cost", "created_at"):
                assert k not in it
        d2 = requests.get(f"{API}/catalog/items", params={"limit": 24, "offset": 24}).json()
        assert not ({i["id"] for i in d["items"]} & {i["id"] for i in d2["items"]})

    def test_items_platform_category_filter(self):
        cat = requests.get(f"{API}/catalog").json()["categories"]
        c = next(x for x in cat if x["platform"] == "tiktok")
        d = requests.get(f"{API}/catalog/items", params={"platform": "tiktok", "category": c["name"], "limit": 200}).json()
        assert d["total"] == c["n"]
        assert all(i["platform"] == "tiktok" and (i["category"] or "Lainnya") == c["name"] for i in d["items"])
        assert min(i["price"] for i in d["items"]) == c["min_price"] or d["total"] > 200

    def test_items_search_and_empty(self):
        d = requests.get(f"{API}/catalog/items", params={"q": "tiktok followers", "limit": 50}).json()
        assert d["total"] > 0
        for i in d["items"]:
            t = (i["name"] + " " + i["category"]).lower()
            assert "tiktok" in t and "followers" in t
        e = requests.get(f"{API}/catalog/items", params={"q": "zzqqxxnonsense"}).json()
        assert e == {"total": 0, "items": []}

    def test_items_bad_limit(self):
        r = requests.get(f"{API}/catalog/items", params={"limit": "abc"})
        assert r.status_code == 400
        r = requests.get(f"{API}/catalog/items", params={"limit": 99999})
        assert r.status_code == 200 and len(r.json()["items"]) == 200

    def test_products_manual_only(self):
        d = requests.get(f"{API}/products").json()
        assert len(d) == 6
        assert all(not p.get("smm_auto") for p in d)
        assert all("smm_cost" not in p and "smm_service_id" not in p for p in d)

    def test_settings_gateway_off(self):
        s = requests.get(f"{API}/settings").json()
        assert s["gateway"]["enabled"] is False and s["gateway"]["client_key"] == ""
        assert all(p["id"] != "otomatis" for p in s["payments"])


# --- auth guards ---
class TestGuards:
    @pytest.mark.parametrize("method,path", [("GET", "/admin/gateway"), ("POST", "/admin/smm/catalog/sync")])
    def test_401(self, method, path):
        r = requests.request(method, API + path, json={})
        assert r.status_code == 401

    def test_notify_bad_signature(self):
        r = requests.post(f"{API}/payment/midtrans", json={"order_id": "AKZ-X", "status_code": "200", "gross_amount": "1000.00", "signature_key": "bad"})
        assert r.status_code == 403


# --- admin ---
class TestAdmin:
    def test_gateway(self, admin):
        d = admin.get(f"{API}/admin/gateway").json()
        assert d["enabled"] is False
        assert d["notify_url"].endswith("/api/payment/midtrans")
        assert "keys_set" in d and "mode" in d
        ST["gw"] = d

    def test_admin_products_default_manual(self, admin):
        d = admin.get(f"{API}/admin/products").json()
        assert all(not p["smm_auto"] for p in d)
        assert len(d) < 100

    def test_admin_products_search_includes_panel(self, admin):
        d = admin.get(f"{API}/admin/products", params={"q": "tiktok followers"}).json()
        assert 0 < len(d) <= 100
        assert any(p["smm_auto"] for p in d)


# --- pay endpoints with manual order ---
class TestPay:
    def test_create_manual_order(self, admin):
        r = requests.post(f"{API}/order", json={"product_id": 1, "qty": 100, "buyer_name": "TEST_Iter8", "whatsapp": WA,
                                                 "target": "@test_iter8", "payment_method": "qris"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["auto_pay"] is False
        ST["code"] = d["code"]
        oid = db_q("SELECT id FROM orders WHERE code=?", (d["code"],))[0]["id"]
        CREATED_ORDERS.append(oid)

    def test_order_otomatis_rejected_when_gateway_off(self):
        r = requests.post(f"{API}/order", json={"product_id": 1, "qty": 100, "buyer_name": "TEST_Iter8", "whatsapp": WA,
                                                 "target": "@x", "payment_method": "otomatis"})
        assert r.status_code == 400

    def test_pay_create_manual_400(self):
        r = requests.post(f"{API}/pay/create", json={"code": ST["code"], "whatsapp": WA})
        assert r.status_code == 400 and "manual" in r.json()["error"]

    def test_pay_wrong_code_wa_404(self):
        for ep in ("create", "status"):
            assert requests.post(f"{API}/pay/{ep}", json={"code": "AKZ-000000-ABCDEF", "whatsapp": WA}).status_code == 404
            assert requests.post(f"{API}/pay/{ep}", json={"code": ST["code"], "whatsapp": "081299999999"}).status_code == 404

    def test_pay_status_manual(self):
        d = requests.post(f"{API}/pay/status", json={"code": ST["code"].lower(), "whatsapp": WA}).json()
        assert d["status"] == "menunggu_pembayaran" and d["paid"] is False

    def test_track_manual(self):
        r = requests.post(f"{API}/order/track", json={"code": ST["code"], "whatsapp": WA})
        assert r.status_code == 200 and r.json()["code"] == ST["code"]

    def test_stock_restored_after_batal(self, admin):
        before = db_q("SELECT stock FROM products WHERE id=1")[0]["stock"]
        oid = CREATED_ORDERS[0]
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"}).status_code == 200
        after = db_q("SELECT stock FROM products WHERE id=1")[0]["stock"]
        assert after == before + 100
