import os, json, threading, time, cgi, io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
os.environ["SMM_API_URL"]="http://127.0.0.1:8765/api.json.php"; os.environ["SMM_WORKER"]="1"
REQS=[]; STATE={"status":"Processing","fail":False}
class H(BaseHTTPRequestHandler):
    def log_message(s,*a): pass
    def do_POST(s):
        ct=s.headers["Content-Type"]; assert ct.startswith("multipart/form-data"), ct
        env={"REQUEST_METHOD":"POST","CONTENT_TYPE":ct,"CONTENT_LENGTH":s.headers["Content-Length"]}
        fs=cgi.FieldStorage(fp=s.rfile,headers=s.headers,environ=env); f={k:fs.getvalue(k) for k in fs.keys()}
        REQS.append(f); a=f["action"]
        if a=="profile": r={"status":True,"data":{"username":"tes","balance":"956"}}
        elif a=="services": r={"status":True,"data":[{"id":"52532","category":"Facebook - Likes","name":"FB Likes HQ","note":"x","min":"100","max":"5000","price":"20000","tipe_logo":"facebook","speed":"Fast"},{"id":"52090","category":"Facebook - Comment","name":"FB Custom Comments","note":"","min":"2","max":"100","price":"50000","tipe_logo":"facebook","speed":"Slow"}]}
        elif a=="order": r={"status":False,"data":{"msg":"Saldo Tidak Mencukupi"}} if STATE["fail"] else {"status":True,"data":{"id":"3126402","start_count":0}}
        elif a=="status": r={"status":True,"data":{"id":f["id"],"status":STATE["status"],"start_count":"0","remains":"10"}}
        b=json.dumps(r).encode(); s.send_response(200); s.send_header("Content-Type","application/json"); s.end_headers(); s.wfile.write(b)
threading.Thread(target=ThreadingHTTPServer(("127.0.0.1",8765),H).serve_forever,daemon=True).start()
import app
def call(m,p,body=None,cookie=""):
    st,hd,b=app.handle(m,p,{"cookie":cookie},json.dumps(body or {}).encode() if m=="POST" else b"")
    return st,dict(hd),json.loads(b)
st,hd,_=call("POST","/api/login",{"username":"admin","password":"admin123"}); ck=hd["Set-Cookie"].split(";")[0]
print(call("POST","/api/admin/smm/services",{"keyword":"facebook"},ck)[0])
print("cfg", call("POST","/api/admin/smm/config",{"api_key":"abcdefghijk123","secret_key":"zzzzyyyyxxxx","markup":30,"interval":30,"auto_forward":True,"auto_status":True},ck)[2])
s,_,d=call("POST","/api/admin/smm/test",{},ck); print("test",s,d)
s,_,d=call("POST","/api/admin/smm/services",{"keyword":"facebook"},ck); print("svc",s,[(x["id"],x["cost"],x["sell"],x["kind"]) for x in d["items"]])
imp=[call("POST","/api/admin/smm/import",x,ck)[2] for x in d["items"]]; print("imp",[(p["id"],p["smm_type"],p["price"],p["unit"]) for p in imp])
print("dup", call("POST","/api/admin/smm/import",d["items"][0],ck)[2])
pq,pk=imp
s,_,o1=call("POST","/api/order",{"product_id":pq["id"],"qty":1000,"buyer_name":"Tes","whatsapp":"081211112222","target":"https://fb.com/x","payment_method":"dana"}); print("order",s,o1.get("total"))
print("komen bad", call("POST","/api/order",{"product_id":pk["id"],"qty":3,"comments":"a\nb","buyer_name":"Tes","whatsapp":"081211112222","target":"https://fb.com/p","payment_method":"dana"})[2])
s,_,o2=call("POST","/api/order",{"product_id":pk["id"],"qty":3,"comments":"satu\n\ndua\ntiga","buyer_name":"Tes","whatsapp":"081211112222","target":"https://fb.com/p","payment_method":"dana"}); print("komen",s)
orders=call("GET","/api/admin/orders",None,ck)[2]; ids={o["code"]:o["id"] for o in orders}
i1,i2=ids[o1["code"]],ids[o2["code"]]
print("status", call("POST","/api/admin/orders/status",{"id":i1,"status":"dibayar"},ck)[2])
time.sleep(7)
o=[x for x in call("GET","/api/admin/orders",None,ck)[2] if x["id"]==i1][0]; print("after fwd", o["status"],o["smm_order_id"],o["smm_status"])
print("order req", {k:v for k,v in REQS[-1].items() if k not in("api_key","secret_key")})
print("refwd", call("POST","/api/admin/smm/forward",{"id":i1},ck)[2])
STATE["fail"]=True
app.SMM_QUEUE.put  # manual path
call("POST","/api/admin/smm/config",{"api_key":"","secret_key":"","markup":30,"interval":30,"auto_forward":False,"auto_status":True},ck)
call("POST","/api/admin/orders/status",{"id":i2,"status":"dibayar"},ck)
s,_,d=call("POST","/api/admin/smm/forward",{"id":i2},ck); print("fwd fail",s,d)
STATE["fail"]=False
s,_,d=call("POST","/api/admin/smm/forward",{"id":i2},ck); print("fwd ok",s,d, "komen sent:", repr(REQS[-1].get("komen")), "qty" in REQS[-1])
STATE["status"]="Success"
s,_,d=call("POST","/api/admin/smm/check",{"id":i1},ck); print("check",s,d)
time.sleep(36)
o=[x for x in call("GET","/api/admin/orders",None,ck)[2] if x["id"]==i2][0]; print("auto status", o["status"], o["smm_status"])
pub=call("GET","/api/products")[2]; print("public leaks cost?", any("smm_cost" in p for p in pub))
print("unauth", app.handle("POST","/api/admin/smm/test",{},b"{}")[0])
