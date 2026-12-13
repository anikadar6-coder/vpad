import sys, asyncio, json, secrets, socket, threading, functools, http.server, pathlib, subprocess, re, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import qrcode
import websockets
import vgamepad as vg
from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QFrame, QVBoxLayout, QHBoxLayout,
    QLabel, QPushButton, QStackedWidget, QTableWidget, QTableWidgetItem, QHeaderView,
    QAbstractItemView, QLineEdit, QMessageBox)

RELAY = "wss://vpad.onrender.com"
PAGE = "https://anikadar6-coder.github.io/vpad/app/"
WEB_DIR = pathlib.Path(getattr(sys, "_MEIPASS", pathlib.Path(__file__).parent)) / "web"
HTTP_PORT = 8080
LAN_WS_PORT = 8765
BEACON_PORT = 8766
IS_WIN = sys.platform.startswith("win")
NO_WIN = subprocess.CREATE_NO_WINDOW if IS_WIN else 0

BUTTONS = {
    "A": vg.XUSB_BUTTON.XUSB_GAMEPAD_A, "B": vg.XUSB_BUTTON.XUSB_GAMEPAD_B,
    "X": vg.XUSB_BUTTON.XUSB_GAMEPAD_X, "Y": vg.XUSB_BUTTON.XUSB_GAMEPAD_Y,
    "LB": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_SHOULDER, "RB": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_SHOULDER,
    "LS": vg.XUSB_BUTTON.XUSB_GAMEPAD_LEFT_THUMB, "RS": vg.XUSB_BUTTON.XUSB_GAMEPAD_RIGHT_THUMB,
    "START": vg.XUSB_BUTTON.XUSB_GAMEPAD_START, "BACK": vg.XUSB_BUTTON.XUSB_GAMEPAD_BACK,
    "GUIDE": vg.XUSB_BUTTON.XUSB_GAMEPAD_GUIDE,
    "UP": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_UP, "DOWN": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_DOWN,
    "LEFT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_LEFT, "RIGHT": vg.XUSB_BUTTON.XUSB_GAMEPAD_DPAD_RIGHT,
}

def local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


class Bridge(QObject):
    changed = Signal()
    scanned = Signal(list)
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.room = secrets.token_hex(3)
        self.secret = secrets.token_urlsafe(12)
        self.lan_token = secrets.token_urlsafe(8)
        self.ip = local_ip()
        self.relay_up = False
        self.phone_relay = False
        self.relay_since = "—"
        self.lan_clients = {}
        self.pad = vg.VX360Gamepad()
        self.relay_url = f"{PAGE}?m=relay&r={self.room}&t={self.secret}"
        self.lan_url = f"http://{self.ip}:{HTTP_PORT}/?m=lan&t={self.lan_token}"
        self.local_url = f"http://localhost:{HTTP_PORT}/?m=lan&t={self.lan_token}"

    # ---------- Arka plan iş parçacıkları ----------

    def start(self):
        threading.Thread(target=self._http, daemon=True).start()
        threading.Thread(target=self._async_main, daemon=True).start()
        threading.Thread(target=self._beacon, daemon=True).start()

    def _http(self):
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass
        handler = functools.partial(Quiet, directory=str(WEB_DIR))
        try:
            http.server.ThreadingHTTPServer(("0.0.0.0", HTTP_PORT), handler).serve_forever()
        except OSError as e:
            self.message.emit(f"HTTP sunucusu açılamadı: {e}")

    def _async_main(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._main())
        except OSError as e:
            self.message.emit(f"Yerel WebSocket açılamadı (port {LAN_WS_PORT} meşgul olabilir): {e}")

    async def _main(self):
        async with websockets.serve(self._lan_handler, "0.0.0.0", LAN_WS_PORT, max_size=2**16):
            await self._relay_loop()

    def _beacon(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        msg = json.dumps({
            "app": "gamepad-bridge",
            "name": socket.gethostname(),
            "port": LAN_WS_PORT,
            "token": self.lan_token,
        }).encode()
        while True:
            try:
                s.sendto(msg, ("255.255.255.255", BEACON_PORT))
            except OSError:
                pass
            time.sleep(1.5)

    # ---------- Kontrolcü ----------

    def reset(self):
        self.pad.reset()
        self.pad.update()

    def apply(self, m):
        t = m.get("type")
        if t == "button":
            b = BUTTONS.get(m["name"])
            if b is not None:
                (self.pad.press_button if m["down"] else self.pad.release_button)(button=b)
        elif t == "stick":
            f = self.pad.left_joystick_float if m["side"] == "L" else self.pad.right_joystick_float
            f(x_value_float=m["x"], y_value_float=m["y"])
        elif t == "trigger":
            f = self.pad.left_trigger_float if m["side"] == "L" else self.pad.right_trigger_float
            f(value_float=m["v"])
        self.pad.update()

    # ---------- Yerel ağ (Wi-Fi ve kablo) ----------

    async def _lan_handler(self, ws):
        try:
            hello = json.loads(await asyncio.wait_for(ws.recv(), 5))
        except Exception:
            return
        if hello.get("token") != self.lan_token:
            await ws.close(4001, "yanlis token")
            return
        if self.lan_clients:
            await ws.close(4003, "baska telefon bagli")
            return
        ip = ws.remote_address[0]
        kind = "Kablo" if ip in ("127.0.0.1", "::1") else "Wi-Fi"
        key = id(ws)
        self.lan_clients[key] = {"ip": ip, "kind": kind, "since": datetime.now().strftime("%H:%M")}
        self.changed.emit()
        try:
            async for raw in ws:
                self.apply(json.loads(raw))
        finally:
            self.lan_clients.pop(key, None)
            self.reset()
            self.changed.emit()

    # ---------- İnternet (relay) ----------

    async def _relay_loop(self):
        while True:
            try:
                async with websockets.connect(RELAY) as ws:
                    self.relay_up = True
                    self.changed.emit()
                    await ws.send(json.dumps({"role": "pc", "room": self.room, "secret": self.secret}))
                    try:
                        async for raw in ws:
                            m = json.loads(raw)
                            t = m.get("type")
                            if t == "reset":
                                self.reset()
                            elif t == "status":
                                phone = bool(m.get("phone"))
                                if phone and not self.phone_relay:
                                    self.relay_since = datetime.now().strftime("%H:%M")
                                self.phone_relay = phone
                                self.changed.emit()
                            else:
                                self.apply(m)
                    finally:
                        self.relay_up = False
                        self.phone_relay = False
                        self.reset()
                        self.changed.emit()
            except Exception as e:
                self.message.emit(f"Relay bağlantısı: {e}")
            await asyncio.sleep(3)

    # ---------- Kablo ----------

    def adb_reverse(self):
        for port in (HTTP_PORT, LAN_WS_PORT):
            try:
                r = subprocess.run(["adb", "reverse", f"tcp:{port}", f"tcp:{port}"],
                                   capture_output=True, text=True, timeout=5, creationflags=NO_WIN)
            except FileNotFoundError:
                return "adb bulunamadı. Android platform-tools kurup PATH'e ekle."
            except subprocess.TimeoutExpired:
                return "adb yanıt vermedi."
            if r.returncode != 0:
                return (r.stderr or r.stdout).strip() or "adb hatası"
        return "Kablo hazır. Telefonda aşağıdaki adresi aç."

    # ---------- Yerel ağ tarama ----------

    def scan(self):
        threading.Thread(target=self._scan, daemon=True).start()

    def _scan(self):
        prefix = ".".join(self.ip.split(".")[:3])

        def ping(i):
            target = f"{prefix}.{i}"
            args = ["ping", "-n", "1", "-w", "300", target] if IS_WIN else ["ping", "-c", "1", target]
            try:
                subprocess.run(args, capture_output=True, timeout=2, creationflags=NO_WIN)
            except Exception:
                pass

        with ThreadPoolExecutor(64) as ex:
            list(ex.map(ping, range(1, 255)))

        out = subprocess.run(["arp", "-a"], capture_output=True, text=True, creationflags=NO_WIN).stdout
        found = {}
        for line in out.splitlines():
            ip_m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", line)
            mac_m = re.search(r"((?:[0-9a-fA-F]{1,2}[:-]){5}[0-9a-fA-F]{1,2})", line)
            if not ip_m or not mac_m:
                continue
            ip = ip_m.group(1)
            mac = mac_m.group(1).replace("-", ":").lower()
            if not ip.startswith(prefix + ".") or ip.endswith(".255") or ip.startswith("224."):
                continue
            if mac == "ff:ff:ff:ff:ff:ff" or mac.startswith("01:00:5e"):
                continue
            found[ip] = mac

        rows = []
        for ip, mac in sorted(found.items(), key=lambda kv: tuple(int(x) for x in kv[0].split("."))):
            try:
                name = socket.gethostbyaddr(ip)[0]
            except Exception:
                name = ""
            rows.append((ip, mac, name))
        self.scanned.emit(rows)


# ---------- Arayüz yardımcıları ----------

def qr_pixmap(text, px=230):
    q = qrcode.QRCode(border=2, box_size=10)
    q.add_data(text)
    q.make(fit=True)
    img = q.make_image(fill_color="black", back_color="white").get_image().convert("RGB")
    w, h = img.size
    qimg = QImage(img.tobytes(), w, h, w * 3, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg).scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.FastTransformation)

def caption(text):
    lbl = QLabel(text)
    lbl.setObjectName("muted")
    lbl.setWordWrap(True)
    return lbl

def make_table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().setVisible(False)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setShowGrid(False)
    return t

def fill_table(t, rows):
    t.setRowCount(len(rows))
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            t.setItem(r, c, QTableWidgetItem(str(val)))

class Card(QFrame):
    def __init__(self, title):
        super().__init__()
        self.setObjectName("card")
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(20, 18, 20, 18)
        self.lay.setSpacing(10)
        t = QLabel(title)
        t.setObjectName("title")
        self.lay.addWidget(t)


# ---------- Ana pencere ----------

class Main(QMainWindow):
    def __init__(self, b):
        super().__init__()
        self.b = b
        self.scan_rows = []
        self.setWindowTitle("Vpad")
        self.resize(1040, 680)

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(26, 22, 26, 18)
        outer.setSpacing(18)

        head = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        h1 = QLabel("Vpad")
        h1.setObjectName("h1")
        titles.addWidget(h1)
        titles.addWidget(caption("Telefonunu PC için sanal Xbox 360 kontrolcüsüne dönüştür"))
        head.addLayout(titles)
        head.addStretch()
        self.pill = QLabel("Başlatılıyor…")
        self.pill.setObjectName("pill")
        head.addWidget(self.pill)
        outer.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(18)
        outer.addLayout(body, 1)

        left = Card("BAĞLANMA YÖNTEMİ")
        seg = QHBoxLayout()
        self.segs = []
        for i, name in enumerate(["İnternet · QR", "Wi-Fi · QR", "Kablo"]):
            btn = QPushButton(name)
            btn.setObjectName("seg")
            btn.setCheckable(True)
            btn.clicked.connect(functools.partial(self.set_page, i))
            seg.addWidget(btn)
            self.segs.append(btn)
        left.lay.addLayout(seg)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.page_internet())
        self.stack.addWidget(self.page_wifi())
        self.stack.addWidget(self.page_cable())
        left.lay.addWidget(self.stack, 1)
        body.addWidget(left, 5)

        right = QVBoxLayout()
        right.setSpacing(18)
        right.addWidget(self.build_connected_card(), 1)
        right.addWidget(self.build_lan_card(), 1)
        body.addLayout(right, 6)

        self.status = caption("")
        outer.addWidget(self.status)

        self.set_page(0)
        self.b.changed.connect(self.refresh)
        self.b.scanned.connect(self.on_scanned)
        self.b.message.connect(self.status.setText)
        self.refresh()

    def set_page(self, i, *_):
        self.stack.setCurrentIndex(i)
        for k, btn in enumerate(self.segs):
            btn.setChecked(k == i)

    def copy_row(self, text):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        field = QLineEdit(text)
        field.setReadOnly(True)
        btn = QPushButton("Kopyala")
        btn.setObjectName("ghost")
        def copy():
            QApplication.clipboard().setText(text)
            self.status.setText("Adres panoya kopyalandı")
        btn.clicked.connect(copy)
        h.addWidget(field, 1)
        h.addWidget(btn)
        return w

    def page_internet(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setSpacing(10)
        qr = QLabel()
        qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr.setPixmap(qr_pixmap(self.b.relay_url))
        l.addWidget(qr, 0, Qt.AlignmentFlag.AlignCenter)
        l.addWidget(caption("Telefonun kamerasıyla okut. Telefon nerede olursa olsun bağlanır, aynı ağda olmak gerekmez."))
        l.addWidget(self.copy_row(self.b.relay_url))
        l.addStretch()
        return w

    def page_wifi(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setSpacing(10)
        qr = QLabel()
        qr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qr.setPixmap(qr_pixmap(self.b.lan_url))
        l.addWidget(qr, 0, Qt.AlignmentFlag.AlignCenter)
        l.addWidget(caption(f"Telefon ve PC aynı Wi-Fi'de olmalı. PC adresi: {self.b.ip}. Veri internete çıkmaz, gecikme en düşük bu modda."))
        l.addWidget(self.copy_row(self.b.lan_url))
        l.addStretch()
        return w

    def page_cable(self):
        w = QWidget()
        l = QVBoxLayout(w)
        l.setSpacing(10)
        l.addWidget(caption(
            "1) Telefonu USB ile tak.\n"
            "2) Telefonda Geliştirici seçenekleri → USB hata ayıklama açık olsun.\n"
            "3) Aşağıdaki düğmeye bas, sonra telefonda adresi aç."))
        btn = QPushButton("Kablo modunu hazırla")
        btn.setObjectName("btn")
        self.cable_msg = caption("")
        def prepare():
            self.cable_msg.setText(self.b.adb_reverse())
        btn.clicked.connect(prepare)
        l.addWidget(btn)
        l.addWidget(self.cable_msg)
        l.addWidget(caption("Telefonun tarayıcısında açılacak adres:"))
        l.addWidget(self.copy_row(self.b.local_url))
        l.addStretch()
        return w

    def build_connected_card(self):
        c = Card("BAĞLI CİHAZLAR")
        self.relay_lbl = caption("")
        c.lay.addWidget(self.relay_lbl)
        self.conn_table = make_table(["Cihaz", "Bağlantı", "Durum / IP", "Saat"])
        c.lay.addWidget(self.conn_table, 1)
        return c

    def build_lan_card(self):
        c = Card("YEREL AĞDAKİ CİHAZLAR")
        top = QHBoxLayout()
        top.addWidget(caption(f"Ağ: {self.b.ip}/24"), 1)
        self.scan_btn = QPushButton("Ağı tara")
        self.scan_btn.setObjectName("ghost")
        self.scan_btn.clicked.connect(self.do_scan)
        top.addWidget(self.scan_btn)
        c.lay.addLayout(top)
        self.lan_table = make_table(["IP", "MAC", "Ad", "Not"])
        c.lay.addWidget(self.lan_table, 1)
        return c

    def do_scan(self):
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("Taranıyor…")
        self.b.scan()

    def on_scanned(self, rows):
        self.scan_rows = rows
        self.scan_btn.setEnabled(True)
        self.scan_btn.setText("Ağı tara")
        self.refresh_lan()

    def refresh_lan(self):
        phone_ips = {c["ip"] for c in self.b.lan_clients.values()}
        rows = [(self.b.ip, "—", socket.gethostname(), "Bu PC")]
        for ip, mac, name in self.scan_rows:
            note = "Telefon (bağlı)" if ip in phone_ips else ""
            rows.append((ip, mac, name or "—", note))
        fill_table(self.lan_table, rows)

    def refresh(self):
        phone_lan = list(self.b.lan_clients.values())
        connected = self.b.phone_relay or bool(phone_lan)
        if connected:
            text = "● Telefon bağlı"
        elif self.b.relay_up:
            text = "PC hazır · telefon bekleniyor"
        else:
            text = "Relay'e bağlanılıyor…"
        self.pill.setText(text)
        self.pill.setProperty("ok", connected)
        self.pill.style().unpolish(self.pill)
        self.pill.style().polish(self.pill)

        relay_state = "bağlı" if self.b.relay_up else "ulaşılamıyor"
        self.relay_lbl.setText(f"İnternet relay: {relay_state}   ·   Oda: {self.b.room}")

        rows = []
        if self.b.phone_relay:
            rows.append(("Telefon", "İnternet (relay)", "Bağlı", self.b.relay_since))
        for c in phone_lan:
            rows.append(("Telefon", c["kind"], c["ip"], c["since"]))
        if not rows:
            rows.append(("—", "—", "Henüz bağlı cihaz yok", "—"))
        fill_table(self.conn_table, rows)
        self.refresh_lan()


STYLE = """
QWidget#root { background: #0a0a0f; }
QWidget { color: #f5f5fa; font-family: 'Segoe UI', 'SF Pro Text', system-ui; font-size: 13px; }
QFrame#card { background: #14141c; border: 1px solid #262634; border-radius: 18px; }
QLabel#title { color: #8a8aa0; font-size: 11px; font-weight: 700; letter-spacing: 1px; }
QLabel#h1 { font-size: 22px; font-weight: 800; }
QLabel#muted { color: #8a8aa0; }
QLabel#pill { border-radius: 12px; padding: 7px 14px; background: #1d1d29; color: #8a8aa0; font-weight: 700; }
QLabel#pill[ok="true"] { background: #123d26; color: #2ecc71; }
QPushButton#seg { background: #1d1d29; border: 1px solid #262634; border-radius: 12px; padding: 9px; color: #8a8aa0; font-weight: 700; }
QPushButton#seg:checked { background: #ff3d5a; border-color: #ff3d5a; color: #ffffff; }
QPushButton#btn { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #ff3d5a, stop:1 #c2185b);
                  color: #ffffff; border: 0; border-radius: 12px; padding: 11px 16px; font-weight: 700; }
QPushButton#btn:disabled { background: #2a2a38; color: #8a8aa0; }
QPushButton#ghost { background: #1d1d29; border: 1px solid #262634; border-radius: 12px; padding: 9px 14px; }
QPushButton#ghost:disabled { color: #8a8aa0; }
QTableWidget { background: #0e0e15; border: 1px solid #262634; border-radius: 12px; }
QHeaderView::section { background: #14141c; color: #8a8aa0; border: 0; padding: 6px; font-weight: 700; }
QLineEdit { background: #0e0e15; border: 1px solid #262634; border-radius: 10px; padding: 8px; color: #f5f5fa; }
"""

def main():
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    try:
        bridge = Bridge()
    except Exception as e:
        QMessageBox.critical(
            None, "Vpad",
            "Sanal kontrolcü oluşturulamadı. ViGEmBus sürücüsünün kurulu olduğundan "
            "ve bilgisayarı yeniden başlattığından emin ol.\n\n" + str(e))
        sys.exit(1)
    bridge.start()
    win = Main(bridge)
    win.show()
    sys.exit(app.exec())

if __name__ == "__main__":
    main()
