# Akszyn Store - pusatpanelsmm.com integration (config, auth, services/reprice errors, product smm fields,
# komen order validation, auto-forward on dibayar with fake keys, manual forward/check errors)
import os
import sqlite3
import time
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

SMM_ENDPOINTS = [("GET", "/admin/smm/config"), ("POST", "/admin/smm/config"), ("POST", "/admin/smm/test"),
                 ("POST", "/admin/smm/services"), ("POST", "/admin/smm/reprice"), ("POST", "/admin/smm/forward"),
                 ("POST", "/admin/smm/check"), ("POST", "/admin/smm/import")]


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    orig = s.get(f"{API}/admin/smm/config").json()
    yield s
    # cleanup: orders then products created by this module (by id), reset smm keys + config
    con = sqlite3.connect(DB)
    for oid in CREATED["orders"]:
        con.execute("DELETE FROM orders WHERE id=?", (oid,))
    for pid in CREATED["products"]:
        con.execute("DELETE FROM products WHERE id=?", (pid,))
    con.execute("UPDATE settings SET value='' WHERE key IN ('smm_api_key','smm_secret_key')")
    con.commit()
    con.close()
    s.post(f"{API}/admin/smm/config", json={"markup": orig["markup"], "interval": orig["interval"],
                                            "auto_forward": orig["auto_forward"], "auto_status": orig["auto_status"]})


def product(**kw):
    d = {"name": "TEST_SMM Produk", "platform": "tiktok", "kind": "followers", "description": "t", "price": 13000,
         "price_per": 1000, "unit": "followers", "min_qty": 10, "max_qty": 5000, "step": 1, "stock": 100000,
         "smm_service_id": "52532", "smm_type": "quantity", "smm_cost": 10000}
    d.update(kw)
    return d


def order(pid, **kw):
    d = {"product_id": pid, "qty": 100, "buyer_name": "TEST_Smm", "whatsapp": "081200000009",
         "target": "@test_smm", "note": "", "payment_method": "dana"}
    d.update(kw)
    return d


def find_order(admin, code):
    return [o for o in admin.get(f"{API}/admin/orders").json() if o["code"] == code][0]


class TestSmmAuth:
    @pytest.mark.parametrize("method,path", SMM_ENDPOINTS)
    def test_unauth_401(self, method, path):
        r = requests.request(method, f"{API}{path}", json={})
        assert r.status_code == 401, f"{path} {r.status_code}"


class TestSmmFlow:
    def test_config_save_mask_and_keep(self, admin):
        r = admin.post(f"{API}/admin/smm/config", json={"api_key": "TESTKEY123456", "secret_key": "TESTSECRET9876",
                                                         "markup": 30, "interval": 60, "auto_forward": True, "auto_status": True})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["api_key"] == "TESTKEY1..." and d["secret_key"] == "TESTSECR..."
        assert d["markup"] == 30 and d["interval"] == 60 and d["auto_forward"] and d["auto_status"]
        # resave with masked values keeps the real keys
        r = admin.post(f"{API}/admin/smm/config", json={**d})
        assert r.status_code == 200
        con = sqlite3.connect(DB)
        vals = dict(con.execute("SELECT key,value FROM settings WHERE key IN ('smm_api_key','smm_secret_key')").fetchall())
        con.close()
        assert vals == {"smm_api_key": "TESTKEY123456", "smm_secret_key": "TESTSECRET9876"}

    @pytest.mark.parametrize("bad", [{"markup": 5000}, {"markup": -1}, {"interval": 10}, {"interval": 99999}, {"markup": "abc"}])
    def test_config_validation(self, admin, bad):
        body = {"api_key": "TESTKEY1...", "secret_key": "TESTSECR...", "markup": 30, "interval": 60,
                "auto_forward": True, "auto_status": True, **bad}
        r = admin.post(f"{API}/admin/smm/config", json=body)
        assert r.status_code == 400 and r.json().get("error"), r.text

    def test_panel_calls_fake_keys_return_error(self, admin):
        for path in ("/admin/smm/test", "/admin/smm/services", "/admin/smm/reprice"):
            r = admin.post(f"{API}{path}", json={"keyword": "tiktok"})
            print(path, r.status_code, r.text)
            assert r.status_code in (400, 424), r.text
            assert r.headers.get("content-type", "").startswith("application/json")
            assert r.json().get("error") == "Panel: APi Key atau Secret Key Salah", r.text

    def test_panel_error_is_auth_rejection_not_404(self, admin):
        # real panel answers 'APi Key atau Secret Key Salah' on /api/json.php; a 404 'Not Found' means wrong SMM_URL
        r = admin.post(f"{API}/admin/smm/test", json={})
        assert "Not Found" not in r.json().get("error", ""), r.json()
        assert r.json()["error"] == "Panel: APi Key atau Secret Key Salah"

    def test_product_smm_fields_and_public_hiding(self, admin):
        r = admin.post(f"{API}/admin/products", json=product())
        assert r.status_code == 200, r.text
        p = r.json()
        CREATED["products"].append(p["id"])
        assert p["smm_service_id"] == "52532" and p["smm_type"] == "quantity" and p["smm_cost"] == 10000
        ap = [x for x in admin.get(f"{API}/admin/products").json() if x["id"] == p["id"]][0]
        assert ap["smm_service_id"] == "52532"
        pub = requests.get(f"{API}/products").json()
        assert all("smm_cost" not in x and "smm_service_id" not in x for x in pub)
        pp = [x for x in pub if x["id"] == p["id"]][0]
        assert pp["smm_type"] == "quantity"

    def test_import_validation(self, admin):
        assert admin.post(f"{API}/admin/smm/import", json={}).status_code == 400
        r = admin.post(f"{API}/admin/smm/import", json={"id": "52532", "name": "TEST dup", "min": 10, "max": 100,
                                                         "cost": 1, "sell": 2, "kind": "followers"})
        assert r.status_code == 400 and "sudah diimpor" in r.json()["error"]

    def test_komen_order_validation(self, admin):
        r = admin.post(f"{API}/admin/products", json=product(name="TEST_SMM Komen", kind="lainnya", unit="komentar",
                                                              min_qty=2, max_qty=50, smm_type="komen", smm_service_id="77777"))
        assert r.status_code == 200, r.text
        pid = r.json()["id"]
        CREATED["products"].append(pid)
        assert r.json()["smm_type"] == "komen"
        r = requests.post(f"{API}/order", json=order(pid, qty=3, comments="a\nb"))
        assert r.status_code == 400 and "3 komentar" in r.json()["error"]
        r = requests.post(f"{API}/order", json=order(pid, qty=2))
        assert r.status_code == 400
        r = requests.post(f"{API}/order", json=order(pid, qty=2, comments="  Mantap  \n\n Bagus sekali \n"))
        assert r.status_code == 200, r.text
        o = find_order(admin, r.json()["code"])
        CREATED["orders"].append(o["id"])
        assert o["comments"] == "Mantap\nBagus sekali" and o["qty"] == 2

    def test_dibayar_autoforward_fails_with_fake_keys(self, admin):
        pid = CREATED["products"][0]
        r = requests.post(f"{API}/order", json=order(pid))
        assert r.status_code == 200, r.text
        oid = find_order(admin, r.json()["code"])["id"]
        CREATED["orders"].append(oid)
        r = admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"})
        assert r.status_code == 200 and r.json()["smm_queued"] is True
        o = None
        for _ in range(15):
            time.sleep(2)
            o = [x for x in admin.get(f"{API}/admin/orders").json() if x["id"] == oid][0]
            if o["smm_status"] == "gagal":
                break
        print("smm_error:", o["smm_error"])
        assert o["smm_status"] == "gagal" and o["smm_error"] and not o["smm_order_id"]
        assert "Not Found" not in o["smm_error"]
        assert o["status"] == "dibayar"
        # manual retry -> error, no crash
        r = admin.post(f"{API}/admin/smm/forward", json={"id": oid})
        assert r.status_code in (400, 424) and r.json()["error"] == "Panel: APi Key atau Secret Key Salah", r.text
        o = [x for x in admin.get(f"{API}/admin/orders").json() if x["id"] == oid][0]
        assert o["smm_error"] == "Panel: APi Key atau Secret Key Salah"
        # check on not-forwarded order
        r = admin.post(f"{API}/admin/smm/check", json={"id": oid})
        assert r.status_code == 400

    def test_non_linked_not_queued(self, admin):
        r = admin.post(f"{API}/admin/products", json=product(name="TEST_SMM Manual", smm_service_id="", smm_cost=0))
        pid = r.json()["id"]
        CREATED["products"].append(pid)
        r = requests.post(f"{API}/order", json=order(pid))
        assert r.status_code == 200, r.text
        oid = find_order(admin, r.json()["code"])["id"]
        CREATED["orders"].append(oid)
        r = admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"})
        assert r.json()["smm_queued"] is False
        r = admin.post(f"{API}/admin/smm/forward", json={"id": oid})
        assert r.status_code == 400 and "belum ditautkan" in r.json()["error"]
        assert admin.post(f"{API}/admin/smm/forward", json={"id": 99999999}).status_code == 404
