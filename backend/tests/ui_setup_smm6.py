"""Setup data for iteration 6 SMM UI retest (writes ids to /tmp/smm6_ids.json)."""
import json, time, requests
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL")][0].rstrip("/")
API = BASE + "/api"
s = requests.Session()
assert s.post(f"{API}/login", json={"username": "admin", "password": "admin123"}).status_code == 200
orig = s.get(f"{API}/admin/smm/config").json()
print("orig cfg", orig)
r = s.post(f"{API}/admin/smm/config", json={"api_key": "TESTKEY123456", "secret_key": "TESTSECRET9876", "markup": orig["markup"],
                                             "interval": orig["interval"], "auto_forward": True, "auto_status": orig["auto_status"]})
print("cfg", r.status_code)
base = {"platform": "tiktok", "description": "t", "price": 13000, "price_per": 1000, "min_qty": 10, "max_qty": 5000,
        "step": 1, "stock": 100000, "smm_cost": 10000}
p1 = s.post(f"{API}/admin/products", json={**base, "name": "TEST_UI6 Linked", "kind": "followers", "unit": "followers",
                                            "smm_service_id": "52532", "smm_type": "quantity"}).json()
p2 = s.post(f"{API}/admin/products", json={**base, "name": "TEST_UI6 Komen", "kind": "lainnya", "unit": "komentar", "min_qty": 2,
                                            "max_qty": 50, "smm_service_id": "52090", "smm_type": "komen"}).json()
ids = {"products": [p1["id"], p2["id"]], "orders": [], "orig": orig}
for _ in range(2):
    o = requests.post(f"{API}/order", json={"product_id": p1["id"], "qty": 100, "buyer_name": "TEST_UI6", "whatsapp": "081200000006",
                                            "target": "@test_ui6", "note": "", "payment_method": "dana"}).json()
    oid = [x for x in s.get(f"{API}/admin/orders").json() if x["code"] == o["code"]][0]["id"]
    ids["orders"].append(oid)
    print("status", s.post(f"{API}/admin/orders/status", json={"id": oid, "status": "dibayar"}).json())
time.sleep(8)
# second order -> batal (failed, non-active)
print("batal", s.post(f"{API}/admin/orders/status", json={"id": ids["orders"][1], "status": "batal"}).status_code)
for x in s.get(f"{API}/admin/orders").json():
    if x["id"] in ids["orders"]:
        print(x["id"], x["status"], x["smm_status"], x["smm_error"])
json.dump(ids, open("/tmp/smm6_ids.json", "w"))
print(ids)
