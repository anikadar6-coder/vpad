import 'dart:io';
import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:mobile_scanner/mobile_scanner.dart';

import 'connection.dart';

const muted = Color(0xFF8A8AA0);
const card = Color(0xFF14141C);
const line = Color(0xFF262634);
const accent = Color(0xFFFF3D5A);

void main() => runApp(const VpadApp());

class VpadApp extends StatelessWidget {
  const VpadApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'Vpad',
        debugShowCheckedModeBanner: false,
        theme: ThemeData(
          useMaterial3: true,
          brightness: Brightness.dark,
          scaffoldBackgroundColor: const Color(0xFF0A0A0F),
          colorScheme: const ColorScheme.dark(primary: accent),
          navigationBarTheme: const NavigationBarThemeData(
            backgroundColor: card,
            indicatorColor: Color(0x33FF3D5A),
          ),
        ),
        home: const Root(),
      );
}

/// Bağlıysa kontrol ekranı, değilse bağlanma sekmeleri
class Root extends StatelessWidget {
  const Root({super.key});

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: link,
        builder: (_, __) => link.connected ? const PadScreen() : const Home(),
      );
}

class Home extends StatefulWidget {
  const Home({super.key});

  @override
  State<Home> createState() => _HomeState();
}

class _HomeState extends State<Home> {
  int _i = 0;

  @override
  void initState() {
    super.initState();
    discovery.start().catchError((_) {});
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(
          title: const Text('Vpad'),
          actions: [
            Center(
              child: Padding(
                padding: const EdgeInsets.only(right: 16),
                child: ListenableBuilder(
                  listenable: link,
                  builder: (_, __) => Text(link.text,
                      style: const TextStyle(color: muted, fontSize: 12)),
                ),
              ),
            ),
          ],
        ),
        body: IndexedStack(
          index: _i,
          children: const [LanTab(), QrTab(), CableTab()],
        ),
        bottomNavigationBar: NavigationBar(
          selectedIndex: _i,
          onDestinationSelected: (i) => setState(() => _i = i),
          destinations: const [
            NavigationDestination(icon: Icon(Icons.wifi), label: 'Yerel ağ'),
            NavigationDestination(icon: Icon(Icons.qr_code_scanner), label: 'QR'),
            NavigationDestination(icon: Icon(Icons.usb), label: 'Kablo'),
          ],
        ),
      );
}

// ---------- Yerel ağ sekmesi ----------

class LanTab extends StatelessWidget {
  const LanTab({super.key});

  @override
  Widget build(BuildContext context) => StreamBuilder<List<LanDevice>>(
        stream: discovery.devices,
        initialData: const [],
        builder: (_, snap) {
          final list = snap.data ?? const [];
          return ListView(
            padding: const EdgeInsets.all(16),
            children: [
              const Text('Yerel ağ',
                  style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
              const SizedBox(height: 4),
              const Text("Aynı Wi-Fi'deki bilgisayarlar otomatik görünür.",
                  style: TextStyle(color: muted)),
              const SizedBox(height: 16),
              if (list.isEmpty)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 40),
                  child: Column(children: [
                    SizedBox(
                        width: 28,
                        height: 28,
                        child: CircularProgressIndicator(strokeWidth: 3)),
                    SizedBox(height: 14),
                    Text('Bilgisayar aranıyor…', style: TextStyle(color: muted)),
                    SizedBox(height: 6),
                    Text('PC uygulaması açık olmalı.',
                        style: TextStyle(color: muted, fontSize: 12)),
                  ]),
                ),
              for (final d in list) DeviceTile(device: d),
            ],
          );
        },
      );
}

class DeviceTile extends StatelessWidget {
  final LanDevice device;
  const DeviceTile({super.key, required this.device});

  @override
  Widget build(BuildContext context) => Card(
        color: card,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(18),
          side: const BorderSide(color: line),
        ),
        margin: const EdgeInsets.only(bottom: 12),
        child: ListTile(
          contentPadding: const EdgeInsets.fromLTRB(18, 8, 12, 8),
          leading: const Icon(Icons.computer, size: 32),
          title: Text(device.name, style: const TextStyle(fontWeight: FontWeight.w700)),
          subtitle: Text(device.ip, style: const TextStyle(color: muted)),
          trailing: FilledButton(
            onPressed: () => link.connectLan(device.ip, device.port, device.token),
            child: const Text('Bağlan'),
          ),
        ),
      );
}

// ---------- QR sekmesi ----------

class QrTab extends StatefulWidget {
  const QrTab({super.key});

  @override
  State<QrTab> createState() => _QrTabState();
}

class _QrTabState extends State<QrTab> {
  bool _busy = false;

  void _onDetect(BarcodeCapture cap) {
    if (_busy || cap.barcodes.isEmpty) return;
    final raw = cap.barcodes.first.rawValue;
    if (raw == null) return;
    final uri = Uri.tryParse(raw);
    if (uri == null) return;
    final q = uri.queryParameters;

    if (q['m'] == 'relay' && q['r'] != null && q['t'] != null) {
      link.connectRelay(q['r']!, q['t']!);
    } else if (q['m'] == 'lan' && q['t'] != null) {
      // Wi-Fi QR'ı: adres PC'nin IP'si, WebSocket portu 8765
      link.connectLan(uri.host, 8765, q['t']!);
    } else {
      return; // tanınmayan QR
    }

    // Aynı kodu art arda okumayı engelle
    setState(() => _busy = true);
    Future.delayed(const Duration(seconds: 4), () {
      if (mounted) setState(() => _busy = false);
    });
  }

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const Text('QR ile bağlan',
                style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
            const SizedBox(height: 4),
            const Text(
                "Bilgisayarındaki Vpad ekranındaki QR kodu okut. Aynı Wi-Fi'de değilsen internet üzerinden bağlanır.",
                style: TextStyle(color: muted)),
            const SizedBox(height: 16),
            Expanded(
              child: ClipRRect(
                borderRadius: BorderRadius.circular(20),
                child: MobileScanner(onDetect: _onDetect),
              ),
            ),
          ],
        ),
      );
}

// ---------- Kablo sekmesi ----------

class CableTab extends StatefulWidget {
  const CableTab({super.key});

  @override
  State<CableTab> createState() => _CableTabState();
}

class _CableTabState extends State<CableTab> {
  final _token = TextEditingController();

  @override
  void dispose() {
    _token.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    if (!Platform.isAndroid) {
      return const Center(
        child: Padding(
          padding: EdgeInsets.all(24),
          child: Text(
            "Kablo modu şu an yalnızca Android'de destekleniyor. iPhone'da Wi-Fi veya internet kullan.",
            textAlign: TextAlign.center,
            style: TextStyle(color: muted),
          ),
        ),
      );
    }
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        const Text('Kablo ile bağlan',
            style: TextStyle(fontSize: 22, fontWeight: FontWeight.w800)),
        const SizedBox(height: 12),
        const Text(
          '1) Telefonu USB ile PC\'ye tak.\n'
          '2) Telefonda USB hata ayıklamayı aç.\n'
          '3) Vpad PC uygulamasında "Kablo modunu hazırla" düğmesine bas.\n'
          "4) PC'de gösterilen token'ı aşağıya yaz ve bağlan.",
          style: TextStyle(color: muted, height: 1.6),
        ),
        const SizedBox(height: 20),
        TextField(
          controller: _token,
          autocorrect: false,
          decoration: InputDecoration(
            labelText: 'Token',
            filled: true,
            fillColor: card,
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(14)),
          ),
        ),
        const SizedBox(height: 14),
        FilledButton(
          style: FilledButton.styleFrom(minimumSize: const Size.fromHeight(52)),
          onPressed: () => link.connectCable(_token.text.trim()),
          child: const Text('Kablo ile bağlan'),
        ),
      ],
    );
  }
}

// ---------- Kontrol ekranı ----------

class PadScreen extends StatelessWidget {
  const PadScreen({super.key});

  @override
  Widget build(BuildContext context) => Scaffold(
        body: SafeArea(
          child: Padding(
            padding: const EdgeInsets.all(12),
            child: Column(
              children: [
                Row(
                  children: [
                    Expanded(
                      child: ListenableBuilder(
                        listenable: link,
                        builder: (_, __) =>
                            Text(link.text, style: const TextStyle(color: muted)),
                      ),
                    ),
                    TextButton(
                      onPressed: link.disconnect,
                      child: const Text('Kes'),
                    ),
                  ],
                ),
                Expanded(
                  child: Row(
                    children: [
                      // Sol taraf: LB, yön tuşları, sol joystick
                      Expanded(
                        child: Column(
                          children: [
                            const Align(
                              alignment: Alignment.centerLeft,
                              child: PadButton('LB', 'LB'),
                            ),
                            const Spacer(),
                            Row(
                              children: [
                                Column(children: [
                                  const PadButton('▲', 'UP'),
                                  Row(children: [
                                    const PadButton('◀', 'LEFT'),
                                    const SizedBox(width: 64),
                                    const PadButton('▶', 'RIGHT'),
                                  ]),
                                  const PadButton('▼', 'DOWN'),
                                ]),
                                const Spacer(),
                                const Stick(),
                              ],
                            ),
                          ],
                        ),
                      ),
                      // Sağ taraf: RB, Y/X/B/A
                      Expanded(
                        child: Column(
                          children: [
                            const Align(
                              alignment: Alignment.centerRight,
                              child: PadButton('RB', 'RB'),
                            ),
                            const Spacer(),
                            Column(children: [
                              const PadButton('Y', 'Y'),
                              Row(mainAxisSize: MainAxisSize.min, children: const [
                                PadButton('X', 'X'),
                                SizedBox(width: 64),
                                PadButton('B', 'B'),
                              ]),
                              const PadButton('A', 'A'),
                            ]),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      );
}

class PadButton extends StatelessWidget {
  final String label, name;
  const PadButton(this.label, this.name, {super.key});

  @override
  Widget build(BuildContext context) => Listener(
        onPointerDown: (_) {
          HapticFeedback.selectionClick();
          link.send({'type': 'button', 'name': name, 'down': true});
        },
        onPointerUp: (_) => link.send({'type': 'button', 'name': name, 'down': false}),
        onPointerCancel: (_) => link.send({'type': 'button', 'name': name, 'down': false}),
        child: Container(
          width: 60,
          height: 60,
          margin: const EdgeInsets.all(3),
          alignment: Alignment.center,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: card,
            border: Border.all(color: line),
          ),
          child: Text(label, style: const TextStyle(fontWeight: FontWeight.w800)),
        ),
      );
}

class Stick extends StatelessWidget {
  const Stick({super.key});
  static const size = 130.0;

  void _move(Offset p) {
    const r = size / 2;
    var x = (p.dx - r) / r;
    var y = -(p.dy - r) / r;
    final m = math.sqrt(x * x + y * y);
    if (m > 1) {
      x /= m;
      y /= m;
    }
    link.send({'type': 'stick', 'side': 'L', 'x': x, 'y': y});
  }

  void _release() => link.send({'type': 'stick', 'side': 'L', 'x': 0.0, 'y': 0.0});

  @override
  Widget build(BuildContext context) => GestureDetector(
        onPanStart: (d) => _move(d.localPosition),
        onPanUpdate: (d) => _move(d.localPosition),
        onPanEnd: (_) => _release(),
        onPanCancel: _release,
        child: Container(
          width: size,
          height: size,
          alignment: Alignment.center,
          decoration: BoxDecoration(
            shape: BoxShape.circle,
            color: const Color(0xFF121219),
            border: Border.all(color: line),
          ),
          child: Container(
            width: 52,
            height: 52,
            decoration: const BoxDecoration(
              shape: BoxShape.circle,
              gradient: RadialGradient(
                center: Alignment(-0.3, -0.4),
                colors: [Colors.white, Color(0xFFB8B8C8)],
              ),
            ),
          ),
        ),
      );
}
