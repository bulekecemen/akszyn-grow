# Akszyn Store: transfer-proof upload (public + admin), auto-expire w/ proof, default_password flag, export column
import base64
import io
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
import requests
from PIL import Image

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    with open("/app/frontend/.env") as f:
        for line in f:
            if line.startswith("REACT_APP_BACKEND_URL="):
                BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
API = BASE_URL + "/api"
ADMIN = {"username": "admin", "password": "admin123"}
DB = "/app/akszyn/data/toko.db"
WA = "081200000777"
CREATED = []


def png_url(color=(200, 30, 30), size=(40, 40), fmt="PNG"):
    b = io.BytesIO()
    Image.new("RGB", size, color).save(b, fmt)
    mime = {"PNG": "png", "JPEG": "jpeg", "WEBP": "webp"}[fmt]
    return f"data:image/{mime};base64," + base64.b64encode(b.getvalue()).decode(), b.getvalue()


@pytest.fixture(scope="module")
def admin():
    s = requests.Session()
    r = s.post(f"{API}/login", json=ADMIN)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.text}")
    yield s
    for oid in CREATED:
        s.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})


def make_order(admin, name="TEST_Proof"):
    r = requests.post(f"{API}/order", json={"product_id": 1, "qty": 1000, "buyer_name": name, "whatsapp": WA,
                                            "target": "@test_proof", "note": "TEST", "payment_method": "dana"})
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    o = [x for x in admin.get(f"{API}/admin/orders").json() if x["code"] == code][0]
    CREATED.append(o["id"])
    return code, o["id"]


def get_order(admin, oid):
    return [x for x in admin.get(f"{API}/admin/orders").json() if x["id"] == oid][0]


class TestProofUpload:
    def test_login_and_me_default_password(self, admin):
        r = requests.post(f"{API}/login", json=ADMIN)
        assert r.json()["default_password"] is True
        assert admin.get(f"{API}/me").json()["default_password"] is True

    def test_upload_success_and_admin_view(self, admin):
        code, oid = make_order(admin)
        assert get_order(admin, oid)["proof_image"] == ""
        # 404 before proof
        assert admin.get(f"{API}/admin/proof/{oid}").status_code == 404
        url, raw = png_url()
        r = requests.post(f"{API}/order/proof", json={"code": code.lower(), "whatsapp": "62" + WA[1:], "image": url})
        assert r.status_code == 200, r.text
        assert r.json()["ok"] and r.json()["code"] == code
        o = get_order(admin, oid)
        assert o["proof_image"].startswith(f"{oid}-") and o["proof_image"].endswith(".png") and o["proof_at"]
        g = admin.get(f"{API}/admin/proof/{oid}")
        assert g.status_code == 200 and g.headers["content-type"].startswith("image/png") and g.content == raw
        assert requests.get(f"{API}/admin/proof/{oid}").status_code == 401
        # re-upload replaces previous file
        old = o["proof_image"]
        url2, raw2 = png_url((10, 200, 10), fmt="JPEG")
        r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": WA, "image": url2})
        assert r.status_code == 200
        o2 = get_order(admin, oid)
        assert o2["proof_image"] != old and o2["proof_image"].endswith(".jpg")
        assert not os.path.exists(f"/app/akszyn/data/uploads/bukti/{old}")
        assert admin.get(f"{API}/admin/proof/{oid}").content == raw2
        # notify proofs since
        n = admin.get(f"{API}/admin/notify", params={"after": 0, "since": "2000-01-01T00:00:00+00:00"}).json()
        assert any(p["id"] == oid for p in n["proofs"])
        # export CSV column
        csv = admin.get(f"{API}/admin/export", params={"type": "orders", "month": (datetime.now(timezone.utc) + timedelta(hours=7)).strftime("%Y-%m")})
        assert csv.status_code == 200
        txt = csv.content.decode("utf-8-sig")
        assert "Bukti Transfer" in txt.splitlines()[0]
        line = [l for l in txt.splitlines() if code in l][0]
        assert "Ada (" in line
        # mark paid then upload not allowed
        assert admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"}).json()["status"] == "dibayar"
        r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": WA, "image": url})
        assert r.status_code == 400 and "tidak sedang menunggu" in r.json()["error"]

    def test_mismatch_and_bad_image(self, admin):
        code, oid = make_order(admin)
        url, _ = png_url()
        r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": "081299999999", "image": url})
        assert r.status_code == 400 and "tidak cocok" in r.json()["error"]
        r = requests.post(f"{API}/order/proof", json={"code": "AKZ-000000-XXXXXX", "whatsapp": WA, "image": url})
        assert r.status_code == 400
        r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": "abc", "image": url})
        assert r.status_code == 400
        for bad in ["data:text/plain;base64,aGVsbG8=", "data:image/png;base64," + base64.b64encode(b"notapng").decode(), "", None]:
            r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": WA, "image": bad})
            assert r.status_code == 400, bad
        big = "data:image/png;base64," + base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * (2 * 1024 * 1024 + 10)).decode()
        r = requests.post(f"{API}/order/proof", json={"code": code, "whatsapp": WA, "image": big})
        assert r.status_code in (400, 413)
        assert get_order(admin, oid)["proof_image"] == ""

    def test_admin_proof_404_unknown(self, admin):
        assert admin.get(f"{API}/admin/proof/99999999").status_code == 404

    def test_expire_skips_orders_with_proof(self, admin):
        code_a, a = make_order(admin, "TEST_ExpireWithProof")
        code_b, b = make_order(admin, "TEST_ExpireNoProof")
        url, _ = png_url()
        assert requests.post(f"{API}/order/proof", json={"code": code_a, "whatsapp": WA, "image": url}).status_code == 200
        old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat(timespec="seconds")
        con = sqlite3.connect(DB)
        con.execute("UPDATE orders SET created_at=? WHERE id IN (?,?)", (old, a, b))
        con.commit(); con.close()
        assert requests.get(f"{API}/products").status_code == 200  # triggers expire
        con = sqlite3.connect(DB)
        st = dict(con.execute("SELECT id,status FROM orders WHERE id IN (?,?)", (a, b)).fetchall())
        con.close()
        assert st[a] == "menunggu_pembayaran"
        assert st[b] == "batal"

    def test_rate_limit(self):
        hits = [requests.post(f"{API}/order/proof", json={"code": "AKZ-X", "whatsapp": WA, "image": ""}).status_code for _ in range(12)]
        assert 429 in hits, hits
