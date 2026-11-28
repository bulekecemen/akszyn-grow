import sys, json, builtins, io, contextlib, os
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent.parent))
os.environ["SMM_API_KEY"]="abcdefghijklmnop"; os.environ["SMM_SECRET_KEY"]="qrstuvwxyz123456"
import smm_panel as m, requests
m.ORDERS_PATH = __import__("pathlib").Path("/tmp/orders_test.json")
if m.ORDERS_PATH.exists(): m.ORDERS_PATH.unlink()
SERVICES=[{"id":"52532","category":"Facebook - Likes","name":"FB Like","note":"- a\n- b","min":"100","max":"5000","price":"20000","tipe_menu":"1","tipe_logo":"facebook","speed":"Fast"},
          {"id":"52090","category":"Facebook - Comment","name":"FB Custom Comment","note":"","min":"5","max":"100","price":"50000","tipe_menu":"2","tipe_logo":"facebook","speed":"Slow"}]
sent=[]
class R:
    def __init__(s,b,code=200): s._b=b; s.status_code=code; s.text=json.dumps(b)
    def json(s): return s._b
mode={"balance":"956","order_fail":False}
def fake_post(url, files=None, data=None, timeout=None):
    req=requests.Request("POST",url,files=files).prepare()
    assert req.headers["Content-Type"].startswith("multipart/form-data"), req.headers
    f={k:v[1].decode() for k,v in files.items()}; sent.append(f)
    a=f["action"]
    if a=="profile": return R({"status":True,"data":{"full_name":"Tes","username":"tes","email":"t@x","balance":mode["balance"]}})
    if a=="services": return R({"status":True,"data":SERVICES})
    if a=="order":
        if mode["order_fail"]: return R({"status":False,"data":{"msg":"Saldo Tidak Mencukupi"}})
        return R({"status":True,"data":{"id":"3126402","start_count":0}})
    if a=="status": return R({"status":True,"data":{"id":f["id"],"status":"Success","start_count":"0","remains":"0"}})
m.requests.post=fake_post
def run(fn, inputs):
    it=iter(inputs); builtins.input=lambda p="": next(it)
    out=io.StringIO()
    with contextlib.redirect_stdout(out):
        try: fn()
        except m.ApiError as e: print("ERR:", m.explain_error(str(e)))
    return out.getvalue()
print(run(m.menu_profile,[]))
print(run(m.menu_services,["facebook comment","52090"])[-400:])
print(run(m.menu_order_quantity,["52532","https://fb.com/x","50"]))
o=run(m.menu_order_quantity,["52532","https://fb.com/x","1000","y"]); print(o); assert "3126402" in o
mode["order_fail"]=True
o=run(m.menu_order_quantity,["52532","https://fb.com/x","1000","y"]); print(o); assert "Saldo Tidak Mencukupi" in o
mode["order_fail"]=False
o=run(m.menu_order_comments,["52090","https://fb.com/p","2",str(__import__("pathlib").Path(__file__).resolve().parent.parent / "comments.txt"),"y"]); print(o)
assert sent[-1]["komen"].count("\n")==9 and "quantity" not in sent[-1], sent[-1]
o=run(m.menu_order_comments,["52090","https://fb.com/p","1","satu","dua","","n"]); print(o[-80:])
m.DRY_RUN=True; n=len(sent)
o=run(m.menu_order_comments,["52090","https://fb.com/p","2",str(__import__("pathlib").Path(__file__).resolve().parent.parent / "comments.txt"),"y"]); print(o[-600:]); assert len(sent)==n+0 or sent[-1]["action"]!="order"
assert "abcdefgh..." in o and "abcdefghijklmnop" not in o
m.DRY_RUN=False
print(run(m.menu_status_once,["3126402"]))
print(run(m.menu_status_poll,["3126402","1","1"]))
print(run(m.menu_history,[]))
os.environ.pop("SMM_API_KEY"); print(run(m.menu_profile,[]))
print("ALL OK")
