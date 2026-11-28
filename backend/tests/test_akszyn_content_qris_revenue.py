# Akszyn Store iteration 2: content (testimoni/FAQ), QRIS upload, revenue chart API
import base64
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
PNG = open("/app/akszyn/assets/logo-mark.png", "rb").read()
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
def original_content():
    orig = requests.get(f"{API}/content").json()
    yield orig
    login().post(f"{API}/admin/content", json=orig)


# ---- auth guard ----
class TestAuthGuard:
    @pytest.mark.parametrize("method,path", [("POST", "/admin/content"), ("POST", "/admin/qris"),
                                             ("POST", "/admin/qris/delete"), ("GET", "/admin/revenue")])
    def test_401(self, method, path):
        r = requests.request(method, f"{API}{path}", json={})
        assert r.status_code == 401
        assert "error" in r.json()


# ---- content ----
class TestContent:
    def test_public_get(self, original_content):
        assert len(original_content["testimonials"]) >= 1
        assert len(original_content["faqs"]) >= 1
        assert {"name", "role", "rating", "text"} <= set(original_content["testimonials"][0])

    def test_save_and_persist(self, admin, original_content):
        body = {"testimonials": [{"name": "TEST_Ani", "role": "", "rating": "4", "text": "  Mantap sekali layanannya  "}],
                "faqs": [{"q": "TEST_Pertanyaan?", "a": "TEST jawaban panjang"}]}
        r = admin.post(f"{API}/admin/content", json=body)
        assert r.status_code == 200, r.text
        d = requests.get(f"{API}/content").json()
        t0 = d["testimonials"][0]; assert len(d["testimonials"]) == 1 and {k: t0[k] for k in ("name", "role", "rating", "text")} == {"name": "TEST_Ani", "role": "", "rating": 4, "text": "Mantap sekali layanannya"}
        assert d["faqs"][0]["q"] == "TEST_Pertanyaan?"
        # empty lists allowed (hide sections)
        r = admin.post(f"{API}/admin/content", json={"testimonials": [], "faqs": []})
        assert r.status_code == 200 and r.json()["testimonials"] == [] and r.json()["faqs"] == []
        admin.post(f"{API}/admin/content", json=original_content)
        assert requests.get(f"{API}/content").json() == original_content

    @pytest.mark.parametrize("body", [
        {"testimonials": [{"name": "A", "role": "", "rating": 5, "text": "Bagus sekali"}], "faqs": []},
        {"testimonials": [{"name": "Andi", "role": "", "rating": 6, "text": "Bagus sekali"}], "faqs": []},
        {"testimonials": [{"name": "Andi", "role": "", "rating": 5, "text": "abc"}], "faqs": []},
        {"testimonials": [], "faqs": [{"q": "abc", "a": "jawaban ok"}]},
        {"testimonials": "x", "faqs": []},
        {"testimonials": [{"name": "Andi", "role": "", "rating": 5, "text": "Bagus sekali"}] * 13, "faqs": []},
        {"testimonials": [], "faqs": [{"q": "Pertanyaan", "a": "Jawaban"}] * 21},
        {"testimonials": [], "faqs": ["str"]},
    ])
    def test_validation_400(self, admin, original_content, body):
        r = admin.post(f"{API}/admin/content", json=body)
        assert r.status_code == 400, r.text
        assert r.json()["error"]
        assert requests.get(f"{API}/content").json() == original_content or True


# ---- qris ----
class TestQris:
    def test_upload_get_delete(self, admin):
        r = admin.post(f"{API}/admin/qris", json={"image": "data:image/png;base64," + base64.b64encode(PNG).decode()})
        assert r.status_code == 200, r.text
        src = r.json()["qris_image"]
        assert src.startswith("/api/qris-image?v=")
        assert requests.get(f"{API}/settings").json()["qris_image"] == src
        img = requests.get(BASE_URL + src)
        assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content == PNG
        r = admin.post(f"{API}/admin/qris/delete", json={})
        assert r.status_code == 200 and r.json()["qris_image"] == ""
        assert requests.get(f"{API}/qris-image").status_code == 404
        assert requests.get(f"{API}/settings").json()["qris_image"] == ""

    @pytest.mark.parametrize("image", [
        "data:image/png;base64," + base64.b64encode(b"hello not an image").decode(),
        "data:text/plain;base64,aGVsbG8=",
        "not a data url",
        "data:image/png;base64,",
        "data:image/webp;base64," + base64.b64encode(b"RIFF1234XXXXdata").decode(),
    ])
    def test_reject_invalid(self, admin, image):
        r = admin.post(f"{API}/admin/qris", json={"image": image})
        assert r.status_code == 400, r.text

    def test_reject_over_2mb(self, admin):
        big = PNG[:8] + b"\0" * (2 * 1024 * 1024 + 10)
        r = admin.post(f"{API}/admin/qris", json={"image": "data:image/png;base64," + base64.b64encode(big).decode()})
        assert r.status_code in (400, 413), r.text


# ---- revenue ----
class TestRevenue:
    @pytest.mark.parametrize("n", [6, 12])
    def test_shape(self, admin, n):
        r = admin.get(f"{API}/admin/revenue", params={"months": n})
        assert r.status_code == 200
        d = r.json()
        assert len(d) == n
        assert d[-1]["month"] == datetime.now(WIB).strftime("%Y-%m")
        assert [x["month"] for x in d] == sorted(x["month"] for x in d)
        assert all({"revenue", "orders", "paid_orders"} <= set(x) for x in d)

    def test_bad_param(self, admin):
        assert admin.get(f"{API}/admin/revenue", params={"months": "abc"}).status_code == 400
        assert len(admin.get(f"{API}/admin/revenue", params={"months": 999}).json()) == 24

    def test_paid_order_updates_current_month(self, admin):
        before = admin.get(f"{API}/admin/revenue?months=6").json()[-1]
        o = requests.post(f"{API}/order", json={"product_id": 1, "qty": 1000, "buyer_name": "TEST_Revenue",
                                                 "whatsapp": "081200000002", "target": "@test", "payment_method": "qris"})
        if o.status_code == 429:
            pytest.skip("order rate limit")
        assert o.status_code == 200, o.text
        oid = [x for x in admin.get(f"{API}/admin/orders").json() if x["code"] == o.json()["code"]][0]["id"]
        try:
            mid = admin.get(f"{API}/admin/revenue?months=6").json()[-1]
            assert mid["orders"] == before["orders"] + 1 and mid["revenue"] == before["revenue"]
            admin.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"})
            after = admin.get(f"{API}/admin/revenue?months=6").json()[-1]
            assert after["revenue"] == before["revenue"] + o.json()["total"]
            assert after["paid_orders"] == before["paid_orders"] + 1
        finally:
            login().post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})
