import asyncio, json, secrets
import qrcode
import websockets
from pynput.keyboard import Controller, Key

RELAY = "wss://SENIN-RELAY.onrender.com"
PAGE = "https://KULLANICI.github.io/vpad/app/"
ROOM = secrets.token_hex(3)
SECRET = secrets.token_urlsafe(12)

# Düğme → klavye tuşu (istediğin gibi değiştir)
KEYMAP = {
    "A": "j", "B": "k", "X": "u", "Y": "i",
    "LB": "q", "RB": "e",
    "START": Key.enter, "BACK": Key.esc,
    "LS": Key.shift, "RS": Key.ctrl,
    "UP": Key.up, "DOWN": Key.down, "LEFT": Key.left, "RIGHT": Key.right,
}
# Sol joystick → WASD
STICK_KEYS = {"up": "w", "down": "s", "left": "a", "right": "d"}
# Tetikler
TRIG_KEYS = {"L": "f", "R": "g"}
TRIG_THRESHOLD = 0.5
STICK_THRESHOLD = 0.4

kb = Controller()
held = set()

def hold(key, down):
    if down and key not in held:
        kb.press(key)
        held.add(key)
    elif not down and key in held:
        kb.release(key)
        held.discard(key)

def release_all():
    for k in list(held):
        kb.release(k)
    held.clear()

def apply(m):
    t = m.get("type")
    if t == "button":
        k = KEYMAP.get(m["name"])
        if k is not None:
            hold(k, m["down"])
    elif t == "stick" and m.get("side") == "L":
        x, y = m["x"], m["y"]
        hold(STICK_KEYS["up"], y > STICK_THRESHOLD)
        hold(STICK_KEYS["down"], y < -STICK_THRESHOLD)
        hold(STICK_KEYS["left"], x < -STICK_THRESHOLD)
        hold(STICK_KEYS["right"], x > STICK_THRESHOLD)
    elif t == "trigger":
        k = TRIG_KEYS.get(m.get("side"))
        if k is not None:
            hold(k, m["v"] > TRIG_THRESHOLD)

async def session():
    async with websockets.connect(RELAY) as ws:
        await ws.send(json.dumps({"role": "pc", "room": ROOM, "secret": SECRET}))
        print("Relay'e bağlandı, telefon bekleniyor…")
        try:
            async for raw in ws:
                m = json.loads(raw)
                if m.get("type") == "reset":
                    release_all()
                elif m.get("type") == "status":
                    print("Telefon:", "bağlı" if m.get("phone") else "yok")
                else:
                    apply(m)
        finally:
            release_all()

def show_qr(text):
    qr = qrcode.QRCode(border=1)
    qr.add_data(text)
    qr.make()
    qr.print_ascii(invert=True)

async def main():
    url = f"{PAGE}?m=relay&r={ROOM}&t={SECRET}"
    print("\nTelefonda bu QR'ı tara ya da adresi aç:")
    show_qr(url)
    print(url)
    while True:
        try:
            await session()
        except Exception as e:
            print("Bağlantı koptu, yeniden deneniyor:", e)
        await asyncio.sleep(3)

if __name__ == "__main__":
    asyncio.run(main())
