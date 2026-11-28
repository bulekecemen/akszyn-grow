# Akszyn Store iteration 4: buyer reviews, proof gallery, public promo banner
# Run with -n 0 right after `sudo supervisorctl restart backend` (review limiter 6/10min, order 10/10min)
import os
import base64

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
PNG_1x1 = ("data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
WA = "081200000044"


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
    data = {"orders": [], "promos": [], "reviews": []}
    yield data
    s = login()
    for rid in data["reviews"]:
        s.post(f"{API}/admin/reviews/delete", json={"id": rid})
    for oid in data["orders"]:
        s.post(f"{API}/admin/orders/status", json={"id": oid, "status": "batal"})
    for pid in data["promos"]:
        s.post(f"{API}/admin/promos/delete", json={"id": pid})
    s.post(f"{API}/admin/gallery", json={"items": []})


def make_order(tracker, **kw):
    b = {"product_id": 1, "qty": 2000, "buyer_name": "TEST_Review Buyer", "whatsapp": WA,
         "target": "@test_review", "note": "", "payment_method": "qris"}
    b.update(kw)
    r = requests.post(f"{API}/order", json=b)
    assert r.status_code == 200, r.text
    o = r.json()
    o["id"] = next(x["id"] for x in login().get(f"{API}/admin/orders").json() if x["code"] == o["code"])
    tracker["orders"].append(o["id"])
    return o


@pytest.fixture(scope="module")
def orders(admin, tracker):
    done = make_order(tracker)
    pending = make_order(tracker)
    r = admin.post(f"{API}/admin/orders/status", json={"id": done["id"], "status": "selesai"})
    assert r.status_code == 200, r.text
    return {"done": done, "pending": pending}


# ---- auth guard ----
class TestGuard:
    @pytest.mark.parametrize("method,path", [("GET", "/admin/reviews"), ("POST", "/admin/reviews/status"),
                                             ("POST", "/admin/reviews/delete"), ("POST", "/admin/gallery")])
    def test_401(self, method, path):
        r = requests.request(method, f"{API}{path}", json={})
        assert r.status_code == 401


# ---- review submission flow (ordered, shares limiter) ----
class TestReviewFlow:
    def review(self, **kw):
        b = {"name": "TEST_Budi", "rating": 4, "text": "TEST_ulasan mantap sekali, cepat prosesnya"}
        b.update(kw)
        return requests.post(f"{API}/review", json=b)

    def test_wrong_code_and_wa(self, orders):
        r1 = self.review(code="AKZ-000000-XXXXXX", whatsapp=WA)
        r2 = self.review(code=orders["done"]["code"], whatsapp="081299999999")
        assert r1.status_code == 400 and "tidak cocok" in r1.json()["error"]
        assert r2.status_code == 400 and "tidak cocok" in r2.json()["error"]

    def test_not_selesai(self, orders):
        r = self.review(code=orders["pending"]["code"], whatsapp=WA)
        assert r.status_code == 400 and "selesai" in r.json()["error"]

    def test_invalid_image(self, orders):
        r = self.review(code=orders["done"]["code"], whatsapp=WA, image="data:image/png;base64,AAAA")
        assert r.status_code == 400

    def test_valid_then_duplicate_then_ratelimit(self, admin, orders, tracker):
        r = self.review(code=orders["done"]["code"].lower(), whatsapp="+62 812-0000-0044", image=PNG_1x1)
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "status": "pending"}
        rev = next(x for x in admin.get(f"{API}/admin/reviews").json() if x["order_id"] == orders["done"]["id"])
        tracker["reviews"].append(rev["id"])
        assert rev["status"] == "pending" and rev["rating"] == 4 and rev["image"].startswith("/api/testi-image/")
        dup = self.review(code=orders["done"]["code"], whatsapp=WA)
        assert dup.status_code == 400 and "sudah" in dup.json()["error"]
        # 6 attempts used -> 7th blocked
        lim = self.review(code=orders["done"]["code"], whatsapp=WA)
        assert lim.status_code == 429

    def test_pending_not_public(self, orders):
        names = [x["name"] for x in requests.get(f"{API}/content").json()["reviews"]]
        assert "TEST_Budi" not in names

    def test_approve_shows_public(self, admin, tracker):
        rid = tracker["reviews"][0]
        r = admin.post(f"{API}/admin/reviews/status", json={"id": rid, "status": "approved"})
        assert r.status_code == 200 and r.json()["status"] == "approved"
        pub = [x for x in requests.get(f"{API}/content").json()["reviews"] if x["name"] == "TEST_Budi"]
        assert len(pub) == 1 and pub[0]["verified"] is True and pub[0]["role"] == "Followers Instagram"
        img = requests.get(BASE_URL + pub[0]["image"])
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"

    def test_reject_hides(self, admin, tracker):
        rid = tracker["reviews"][0]
        assert admin.post(f"{API}/admin/reviews/status", json={"id": rid, "status": "rejected"}).status_code == 200
        names = [x["name"] for x in requests.get(f"{API}/content").json()["reviews"]]
        assert "TEST_Budi" not in names

    def test_status_validation(self, admin, tracker):
        assert admin.post(f"{API}/admin/reviews/status", json={"id": tracker["reviews"][0], "status": "x"}).status_code == 400
        assert admin.post(f"{API}/admin/reviews/status", json={"id": 99999999, "status": "approved"}).status_code == 404

    def test_delete(self, admin, tracker):
        rid = tracker["reviews"].pop()
        assert admin.post(f"{API}/admin/reviews/delete", json={"id": rid}).status_code == 200
        assert admin.post(f"{API}/admin/reviews/delete", json={"id": rid}).status_code == 404
        assert all(x["id"] != rid for x in admin.get(f"{API}/admin/reviews").json())


# ---- gallery ----
class TestGallery:
    def test_validation(self, admin, tracker):
        assert admin.post(f"{API}/admin/gallery", json={"items": [{"image": "https://evil.com/x.png", "caption": ""}]}).status_code == 400
        assert admin.post(f"{API}/admin/gallery", json={"items": [{"image": "/api/testi-image/0123456789abcdef.png"}]}).status_code == 400
        assert admin.post(f"{API}/admin/gallery", json={"items": [{"caption": "x"}]}).status_code == 400
        assert admin.post(f"{API}/admin/gallery", json={"items": "x"}).status_code == 400

    def test_save_and_public(self, admin, tracker):
        urls = [admin.post(f"{API}/admin/testi-image", json={"image": PNG_1x1}).json()["url"] for _ in range(2)]
        r = admin.post(f"{API}/admin/gallery", json={"items": [{"image": urls[0], "caption": "TEST_cap1"},
                                                                {"image": urls[1], "caption": ""}]})
        assert r.status_code == 200, r.text
        g = requests.get(f"{API}/content").json()["gallery"]
        assert [x["image"] for x in g] == urls and g[0]["caption"] == "TEST_cap1"
        # reorder
        admin.post(f"{API}/admin/gallery", json={"items": [{"image": urls[1], "caption": "b"}, {"image": urls[0], "caption": "a"}]})
        g = requests.get(f"{API}/content").json()["gallery"]
        assert [x["image"] for x in g] == urls[::-1]
        assert admin.post(f"{API}/admin/gallery", json={"items": []}).status_code == 200
        assert requests.get(f"{API}/content").json()["gallery"] == []


# ---- public promo banner ----
class TestPublicPromos:
    def save(self, admin, tracker, **kw):
        body = {"code": "TEST_P", "description": "TEST", "type": "percent", "value": 5, "min_total": 0,
                "max_discount": 0, "quota": 0, "expires": "", "active": True}
        body.update(kw)
        r = admin.post(f"{API}/admin/promos", json=body)
        assert r.status_code == 200, r.text
        if r.json()["id"] not in tracker["promos"]:
            tracker["promos"].append(r.json()["id"])
        return r.json()

    def codes(self):
        r = requests.get(f"{API}/promos/active")
        assert r.status_code == 200
        return [p["code"] for p in r.json()]

    def test_filters(self, admin, tracker):
        self.save(admin, tracker, code="TEST_PUB")
        self.save(admin, tracker, code="TEST_HIDDEN", public=False)
        self.save(admin, tracker, code="TEST_OFF", active=False)
        self.save(admin, tracker, code="TEST_EXP", expires="2020-01-01")
        full = self.save(admin, tracker, code="TEST_FULL", quota=1)
        c = self.codes()
        assert "HEMAT10" in c and "TEST_PUB" in c and "TEST_FULL" in c
        assert not {"TEST_HIDDEN", "TEST_OFF", "TEST_EXP"} & set(c)
        # use the only quota slot -> disappears
        make_order(tracker, promo_code="TEST_FULL")
        assert "TEST_FULL" not in self.codes()
        hidden = next(p for p in admin.get(f"{API}/admin/promos").json() if p["code"] == "TEST_HIDDEN")
        assert hidden["public"] in (0, False)
        _ = full

    def test_order_with_hemat10_regression(self, admin, tracker):
        before = next(p for p in admin.get(f"{API}/admin/promos").json() if p["code"] == "HEMAT10")["used"]
        o = make_order(tracker, promo_code="hemat10")
        assert o["discount"] == 3000 and o["total"] == 27000
        admin.post(f"{API}/admin/orders/status", json={"id": o["id"], "status": "batal"})
        after = next(p for p in admin.get(f"{API}/admin/promos").json() if p["code"] == "HEMAT10")["used"]
        assert after == before
