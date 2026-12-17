import 'dart:async';
import 'dart:convert';
import 'dart:io';

/// Discovers any PharmaTwin AI backend on the same Wi-Fi/hotspot/LAN via:
/// 1) UDP broadcast discovery on port 8001 (PHARMATWIN_DISCOVER)
/// 2) Local interface gateway / common LAN hosts / fast /24 TCP port 8000 scan
Future<List<String>> discoverLanApiUrls() async {
  final found = <String>{};

  // Step 1: Collect device's own non-loopback IPv4 interfaces
  final localIps = <String>[];
  try {
    final interfaces = await NetworkInterface.list(
      type: InternetAddressType.IPv4,
      includeLoopback: false,
    );
    for (final iface in interfaces) {
      for (final addr in iface.addresses) {
        if (!addr.isLoopback && addr.address.contains('.')) {
          localIps.add(addr.address);
        }
      }
    }
  } catch (_) {}

  // Step 2: Send UDP broadcast discovery on port 8001
  try {
    final socket = await RawDatagramSocket.bind(InternetAddress.anyIPv4, 0);
    socket.broadcastEnabled = true;
    final payload = utf8.encode('PHARMATWIN_DISCOVER');
    socket.send(payload, InternetAddress('255.255.255.255'), 8001);
    for (final ip in localIps) {
      final parts = ip.split('.');
      if (parts.length == 4) {
        final bcast = '${parts[0]}.${parts[1]}.${parts[2]}.255';
        socket.send(payload, InternetAddress(bcast), 8001);
      }
    }

    final completer = Completer<void>();
    final timer = Timer(const Duration(milliseconds: 900), () {
      if (!completer.isCompleted) completer.complete();
    });
    final sub = socket.listen((event) {
      if (event == RawSocketEvent.read) {
        final dg = socket.receive();
        if (dg != null) {
          try {
            final msg = jsonDecode(utf8.decode(dg.data));
            if (msg is Map && msg['service']?.toString().contains('PharmaTwin') == true) {
              final port = msg['port'] ?? 8000;
              final prefix = msg['api_prefix'] ?? '/api/v1';
              found.add('http://${dg.address.address}:$port$prefix');
            }
          } catch (_) {}
        }
      }
    });
    await completer.future;
    timer.cancel();
    await sub.cancel();
    socket.close();
  } catch (_) {}

  if (found.isNotEmpty) {
    return found.toList();
  }

  // Step 3: Fast parallel TCP port-8000 scan on active local /24 subnets (handles APs blocking UDP broadcast)
  for (final ip in localIps) {
    final parts = ip.split('.');
    if (parts.length != 4) continue;
    final prefix = '${parts[0]}.${parts[1]}.${parts[2]}';
    final candidates = <String>[];
    for (var host = 1; host <= 254; host++) {
      final targetIp = '$prefix.$host';
      if (targetIp != ip) candidates.add(targetIp);
    }

    const batchSize = 48;
    for (var i = 0; i < candidates.length; i += batchSize) {
      final chunk = candidates.sublist(
        i,
        i + batchSize > candidates.length ? candidates.length : i + batchSize,
      );
      await Future.wait(chunk.map((targetIp) async {
        try {
          final s = await Socket.connect(
            targetIp,
            8000,
            timeout: const Duration(milliseconds: 350),
          );
          s.destroy();
          found.add('http://$targetIp:8000/api/v1');
        } catch (_) {}
      }));
      if (found.isNotEmpty) break;
    }
  }

  return found.toList();
}
