import asyncio, json, os
import websockets

PORT = int(os.environ.get("PORT", "8765"))
rooms = {}  # room -> {"secret": str, "pc": ws|None, "phone": ws|None}

async def notify(r):
    for role in ("pc", "phone"):
        peer = r[role]
        if peer:
            msg = json.dumps({"type": "status", "pc": r["pc"] is not None, "phone": r["phone"] is not None})
            try:
                await peer.send(msg)
            except websockets.ConnectionClosed:
                pass

async def reset_pc(r):
    if r["pc"]:
        try:
            await r["pc"].send(json.dumps({"type": "reset"}))
        except websockets.ConnectionClosed:
            pass

async def handler(ws):
    try:
        hello = json.loads(await asyncio.wait_for(ws.recv(), 10))
    except Exception:
        return
    role = hello.get("role")
    room = str(hello.get("room", ""))
    secret = str(hello.get("secret", ""))
    if role not in ("pc", "phone") or not room or not secret:
        await ws.close(4000, "gecersiz istek")
        return

    if role == "pc":
        r = rooms.setdefault(room, {"secret": secret, "pc": None, "phone": None})
        other_role = "phone"
    else:
        r = rooms.get(room)
        if r is None:
            await ws.close(4001, "oda yok")
            return
        other_role = "pc"

    if r["secret"] != secret:
        await ws.close(4001, "yanlis kod")
