# UI setup for iteration 7 (lacak + profit chart). Creates TEST_ product (no service id) + orders. Writes /tmp/ids7.json.
import json, sqlite3, requests
BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0].rstrip("/")
API = BASE + "/api"
s = requests.Session()
assert s.post(f"{API}/login", json={"username": "admin", "password": "admin123"}).status_code == 200
r = s.post(f"{API}/admin/products", json={"name": "TEST_UI Profit", "platform": "tiktok", "kind": "followers", "description": "t",
    "price": 15000, "price_per": 1000, "unit": "followers", "min_qty": 10, "max_qty": 5000, "step": 1, "stock": 100000,
    "smm_service_id": "", "smm_type": "quantity", "smm_cost": 10000})
con = sqlite3.connect("/app/akszyn/data/toko.db")
pid = r.json().get("id") or con.execute("SELECT id FROM products WHERE name='TEST_UI Profit' ORDER BY id DESC").fetchone()[0]
out = {"pid": pid, "orders": {}}
for st in ("selesai", "batal", "menunggu_pembayaran", "diproses"):
    o = requests.post(f"{API}/order", json={"product_id": pid, "qty": 200, "buyer_name": "TEST_UI", "whatsapp": "081200000888",
        "target": "@t", "note": "", "payment_method": "qris"}).json()
    oid = con.execute("SELECT id FROM orders WHERE code=?", (o["code"],)).fetchone()[0]
    if st != "menunggu_pembayaran":
        s.post(f"{API}/admin/orders/status", json={"id": oid, "status": st})
    out["orders"][st] = {"id": oid, "code": o["code"]}
json.dump(out, open("/tmp/ids7.json", "w"))
print(out, s.get(f"{API}/admin/revenue").json()[-1])
