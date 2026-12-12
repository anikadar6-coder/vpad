import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:web_socket_channel/web_socket_channel.dart';

const relayUrl = 'wss://SENIN-RELAY.onrender.com';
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
