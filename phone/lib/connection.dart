import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

const relayUrl = 'wss://vpad.onrender.com';
const beaconPort = 8766;

/// Yerel ağda bulunan bir PC
class LanDevice {
  final String name, ip, token;
  final int port;
  DateTime seen;
  LanDevice(this.name, this.ip, this.port, this.token) : seen = DateTime.now();
}

/// PC'lerin yaydığı UDP duyurularını dinler
class Discovery {
  RawDatagramSocket? _sock;
  Timer? _prune;
  final _devices = <String, LanDevice>{};
  final _out = StreamController<List<LanDevice>>.broadcast();

  Stream<List<LanDevice>> get devices => _out.stream;

  Future<void> start() async {
    if (_sock != null) return;
    final sock = await RawDatagramSocket.bind(
        InternetAddress.anyIPv4, beaconPort, reuseAddress: true);
    _sock = sock;
    sock.broadcastEnabled = true;
    sock.listen((event) {
      if (event != RawSocketEvent.read) return;
      final dg = sock.receive();
      if (dg == null) return;
      try {
        final m = jsonDecode(utf8.decode(dg.data)) as Map<String, dynamic>;
        if (m['app'] != 'gamepad-bridge') return;
        final ip = dg.address.address;
        _devices[ip] = LanDevice(
          m['name'] as String,
          ip,
          m['port'] as int,
          m['token'] as String,
        );
        _emit();
      } catch (_) {}
    });
    // 6 saniyedir duyuru gelmeyen PC'leri listeden çıkar
    _prune = Timer.periodic(const Duration(seconds: 2), (_) {
      final now = DateTime.now();
      _devices.removeWhere((_, d) => now.difference(d.seen).inSeconds > 6);
      _emit();
    });
  }

  void _emit() => _out.add(_devices.values.toList());

  void stop() {
    _prune?.cancel();
    _sock?.close();
    _sock = null;
  }
}

/// PC'ye giden WebSocket bağlantısı (Wi-Fi, internet, kablo)
class PadLink extends ChangeNotifier {
  WebSocketChannel? _ch;
  int _gen = 0; // eski bağlantıların olaylarını yok saymak için
  bool connected = false;
  String text = 'Bağlı değil';

  Future<void> connectLan(String ip, int port, String token) =>
      _open(Uri.parse('ws://$ip:$port'), {'token': token}, 'PC (Wi-Fi)');

  Future<void> connectRelay(String room, String secret) =>
      _open(Uri.parse(relayUrl),
          {'role': 'phone', 'room': room, 'secret': secret}, 'PC (internet)');

  Future<void> connectCable(String token) =>
      _open(Uri.parse('ws://127.0.0.1:8765'), {'token': token}, 'PC (kablo)');

  Future<void> _open(Uri uri,
