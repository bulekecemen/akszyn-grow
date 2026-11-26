# Akszyn Store API regression tests (public catalog, orders, admin auth, admin CRUD, settings, password)
import os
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
CREATED_ORDERS = []


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"admin login failed {r.status_code} {r.text}")
    yield s
    # cleanup: cancel test orders (restores stock); no delete endpoint exists.
    # fresh login: password-change test (other xdist worker) invalidates older sessions
    c = requests.Session()
    c.post(f"{API}/login", json=ADMIN)
    for oid in CREATED_ORDERS:
        c.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})


def valid_order(**kw):
    d = {"product_id": 1, "qty": 1000, "buyer_name": "TEST_Buyer", "whatsapp": "081200000001",
         "target": "@test_account", "note": "TEST", "payment_method": "dana"}
    d.update(kw)
    return d


# ---- public ----
class TestPublic:
    def test_products(self):
        r = requests.get(f"{API}/products")
        assert r.status_code == 200
        data = r.json()
        assert len(data) >= 6
        p1 = [p for p in data if p["id"] == 1][0]
        assert p1["price"] == 15000 and p1["price_per"] == 1000
        assert all(p["active"] for p in data)

    def test_settings_stats(self):
        s = requests.get(f"{API}/settings").json()
        assert s["wa_number"].startswith("62")
        assert {m["id"] for m in s["payments"]} >= {"qris", "dana"}
        st = requests.get(f"{API}/stats").json()
        assert {"products", "customers", "completed"} <= set(st)

    def test_unknown_endpoint(self):
        assert requests.get(f"{API}/nope").status_code == 404


# ---- orders ----
class TestOrder:
    def test_invalid_json(self):
        r = requests.post(f"{API}/order", data="{bad", headers={"Content-Type": "application/json"})
        assert r.status_code == 400 and "error" in r.json()

    @pytest.mark.parametrize("override", [
        {"qty": 50}, {"qty": 10**8}, {"qty": 150}, {"whatsapp": "123"}, {"product_id": 99999},
        {"payment_method": "paypal"}, {"buyer_name": "A"}, {"target": ""}, {"qty": "abc"}, {"qty": True},
    ])
    def test_invalid_fields(self, override):
        r = requests.post(f"{API}/order", json=valid_order(**override))
        assert r.status_code == 400, r.text
        assert "error" in r.json()

    def test_valid_order(self, admin):
        r = requests.post(f"{API}/order", json=valid_order())
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "menunggu_pembayaran"
        assert d["total"] == 15000
        assert d["code"].startswith("AKZ-")
        assert d["payment"]["id"] == "dana"
        orders = admin.get(f"{API}/admin/orders").json()
        o = [x for x in orders if x["code"] == d["code"]][0]
        CREATED_ORDERS.append(o["id"])
        assert o["whatsapp"] == "6281200000001" and o["buyer_name"] == "TEST_Buyer"


# ---- admin auth ----
ADMIN_ENDPOINTS = [
    ("GET", "/admin/stats"), ("GET", "/admin/orders"), ("GET", "/admin/products"), ("GET", "/admin/settings"),
    ("POST", "/admin/orders/status"), ("POST", "/admin/products"), ("POST", "/admin/products/1/delete"),
    ("POST", "/admin/settings"), ("POST", "/admin/password"),
]


class TestAdminAuth:
    @pytest.mark.parametrize("method,path", ADMIN_ENDPOINTS)
    def test_unauth_401(self, method, path):
        r = requests.request(method, f"{API}{path}", json={})
        assert r.status_code == 401, f"{path} -> {r.status_code}"

    def test_wrong_password(self):
        r = requests.post(f"{API}/login", json={"username": "admin", "password": "wrong"})
        assert r.status_code == 401

    def test_login_me_logout(self):
        s = requests.Session()
        r = s.post(f"{API}/login", json=ADMIN)
        assert r.status_code == 200
        assert "HttpOnly" in r.headers.get("set-cookie", "")
        assert s.get(f"{API}/me").json()["username"] == "admin"
        assert s.post(f"{API}/logout", json={}).status_code == 200
        assert s.get(f"{API}/me").status_code == 401


# ---- admin ops ----
class TestAdminOps:
    def test_status_revenue_and_stock(self, admin):
        r = requests.post(f"{API}/order", json=valid_order(product_id=6, qty=1, payment_method="qris"))
        assert r.status_code == 200
        code = r.json()["code"]
        oid = [x for x in admin.get(f"{API}/admin/orders").json() if x["code"] == code][0]["id"]
        CREATED_ORDERS.append(oid)
        stock_after_order = [p for p in admin.get(f"{API}/admin/products").json() if p["id"] == 6][0]["stock"]
        rev0 = admin.get(f"{API}/admin/stats").json()["revenue"]
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"}).status_code == 200
        assert admin.get(f"{API}/admin/stats").json()["revenue"] == rev0 + 35000
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"}).status_code == 200
        stock = [p for p in admin.get(f"{API}/admin/products").json() if p["id"] == 6][0]["stock"]
        assert stock == stock_after_order + 1
        assert admin.get(f"{API}/admin/stats").json()["revenue"] == rev0
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "xx"}).status_code == 400
        assert admin.post(f"{API}/admin/orders/status", json={"id": 99999999, "status": "dibayar"}).status_code == 404

    def test_product_create_deactivate_activate(self, admin):
        payload = {"name": "TEST_Produk API", "platform": "lainnya", "kind": "lainnya", "description": "t",
                   "price": 1234, "price_per": 1, "unit": "pcs", "min_qty": 1, "max_qty": 5, "step": 1, "stock": 5}
        r = admin.post(f"{API}/admin/products", json=payload)
        assert r.status_code == 200, r.text
        p = r.json()
        pid = p["id"]
        assert p["name"] == "TEST_Produk API" and p["active"] is True
        assert any(x["id"] == pid for x in requests.get(f"{API}/products").json())
        # edit
        r = admin.post(f"{API}/admin/products", json={**payload, "id": pid, "price": 2000})
        assert r.json()["price"] == 2000
        # deactivate
        assert admin.post(f"{API}/admin/products/{pid}/delete", json={}).status_code == 200
        assert not any(x["id"] == pid for x in requests.get(f"{API}/products").json())
        assert requests.post(f"{API}/order", json=valid_order(product_id=pid, qty=1)).status_code == 400
        # activate
        r = admin.post(f"{API}/admin/products", json={**payload, "id": pid, "active": True})
        assert r.json()["active"] is True
        assert any(x["id"] == pid for x in requests.get(f"{API}/products").json())
        # leave deactivated (no hard delete endpoint)
        admin.post(f"{API}/admin/products/{pid}/delete", json={})
        # validation
        assert admin.post(f"{API}/admin/products", json={**payload, "min_qty": 10, "max_qty": 1}).status_code == 400
        assert admin.post(f"{API}/admin/products/999999/delete", json={}).status_code == 404

    def test_settings_roundtrip(self, admin):
        orig = admin.get(f"{API}/admin/settings").json()
        new = {"wa_number": "081299998888", "payments": orig["payments"] + [{"name": "TEST Pay", "account": "1", "holder": "X"}]}
        r = admin.post(f"{API}/admin/settings", json=new)
        assert r.status_code == 200, r.text
        assert r.json()["wa_number"] == "6281299998888"
        assert requests.get(f"{API}/settings").json()["wa_number"] == "6281299998888"
        assert admin.post(f"{API}/admin/settings", json={"wa_number": "1", "payments": orig["payments"]}).status_code == 400
        assert admin.post(f"{API}/admin/settings", json={"wa_number": orig["wa_number"], "payments": []}).status_code == 400
        # restore
        r = admin.post(f"{API}/admin/settings", json=orig)
        assert r.json() == orig

    def test_password_change_and_restore(self):
        s = requests.Session()
        assert s.post(f"{API}/login", json=ADMIN).status_code == 200
        assert s.post(f"{API}/admin/password", json={"old_password": "bad", "new_password": "newpass123"}).status_code == 400
        assert s.post(f"{API}/admin/password", json={"old_password": "admin123", "new_password": "short"}).status_code == 400
        try:
            assert s.post(f"{API}/admin/password", json={"old_password": "admin123", "new_password": "TestPass999"}).status_code == 200
            assert requests.post(f"{API}/login", json={"username": "admin", "password": "TestPass999"}).status_code == 200
            assert requests.post(f"{API}/login", json=ADMIN).status_code == 401
            assert s.get(f"{API}/me").status_code == 200  # current session kept
        finally:
            r = s.post(f"{API}/admin/password", json={"old_password": "TestPass999", "new_password": "admin123"})
            assert r.status_code == 200
        assert requests.post(f"{API}/login", json=ADMIN).status_code == 200
