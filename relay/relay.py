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
        return

    if r[role]:
        await r[role].close(4003, "yeni baglanti")
    if role == "phone":
        await reset_pc(r)
    r[role] = ws
    await notify(r)

    try:
        async for raw in ws:
            peer = r[other_role]
            if peer:
                try:
                    await peer.send(raw)
                except websockets.ConnectionClosed:
                    pass
    except websockets.ConnectionClosed:
        pass
    finally:
        if r[role] is ws:
            r[role] = None
            if role == "phone":
                await reset_pc(r)
            await notify(r)

async def main():
    async with websockets.serve(handler, "0.0.0.0", PORT, max_size=2**16):
        print(f"Relay {PORT} portunda çalışıyor")
        await asyncio.Future()

if __name__ == "__main__":
    asyncio.run(main())
