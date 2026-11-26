"""Adaptor ASGI tipis: meneruskan semua request /api ke handler Akszyn Store (app.py)."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "akszyn"))
from app import handle  # noqa: E402


async def app(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            msg = await receive()
            if msg["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            elif msg["type"] == "lifespan.shutdown":
                await send({"type": "lifespan.shutdown.complete"})
                return
    if scope["type"] != "http":
        return
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if not msg.get("more_body") or len(body) > 4 * 1024 * 1024 + 1:
            break
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
    ip = headers.get("x-forwarded-for", "").split(",")[-1].strip() or (scope.get("client") or ["?"])[0]
    status, out_headers, out = await asyncio.to_thread(handle, scope["method"], scope["path"] + ("?" + scope["query_string"].decode("latin-1") if scope["query_string"] else ""), headers, body, ip)
    await send({"type": "http.response.start", "status": status,
                "headers": [(k.lower().encode(), v.encode()) for k, v in out_headers]})
    await send({"type": "http.response.body", "body": out})
