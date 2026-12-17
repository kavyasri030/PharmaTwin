import 'dart:async';
import 'dart:convert';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../constants/app_constants.dart';
import '../providers/auth_provider.dart';
import 'api_client.dart';
import 'ws_client.dart';

class SyncState {
  final bool isConnected;
  final Map<String, dynamic> clients;
  final Map<String, dynamic> llamaStatus;
  final Map<String, dynamic> twinState;
  final Map<String, dynamic>? lastSimulation;
  final String dbMode;

  const SyncState({
    this.isConnected = false,
    this.clients = const {'total': 0, 'web': 0, 'app': 0},
    this.llamaStatus = const {'available': false, 'model': 'llama3:latest'},
    this.twinState = const {
      'drug_name': '',
      'dosage_form': 'Tablet',
      'temperature_c': 25.0,
      'humidity_rh': 60.0,
      'ph_level': 7.0,
      'time_months': 0.0,
      'drug_load_percent': 40.0,
    },
    this.lastSimulation,
    this.dbMode = 'local_json',
  });

  SyncState copyWith({
    bool? isConnected,
    Map<String, dynamic>? clients,
    Map<String, dynamic>? llamaStatus,
    Map<String, dynamic>? twinState,
    Map<String, dynamic>? lastSimulation,
    String? dbMode,
  }) {
    return SyncState(
      isConnected: isConnected ?? this.isConnected,
      clients: clients ?? this.clients,
      llamaStatus: llamaStatus ?? this.llamaStatus,
      twinState: twinState ?? this.twinState,
      lastSimulation: lastSimulation ?? this.lastSimulation,
      dbMode: dbMode ?? this.dbMode,
    );
  }
}

class RealtimeSyncService extends StateNotifier<SyncState> {
  final ApiClient _apiClient;
  final StreamController<Map<String, dynamic>> _events =
      StreamController<Map<String, dynamic>>.broadcast();

  WsClient? _ws;
  Timer? _reconnectTimer;
  Timer? _pingTimer;
  bool _disposed = false;
  bool _connecting = false;

  RealtimeSyncService(this._apiClient) : super(const SyncState()) {
    connect();
  }

  Stream<Map<String, dynamic>> get events => _events.stream;

  Future<void> connect() async {
    if (_disposed || _connecting) return;
    _connecting = true;

    try {
      String? token;
      try {
        token = await const FlutterSecureStorage().read(key: AppConstants.kAccessToken);
      } catch (_) {}
      if (token == null || token.isEmpty) {
        _connecting = false;
        return;
      }

      final baseUrl = await _apiClient.resolveBaseUrl();
      final wsUrl = '${AppConstants.wsUrlForBase(baseUrl)}&token=${Uri.encodeComponent(token)}';
      await _ws?.close();
      _ws = await WsClient.connect(wsUrl);

      if (_disposed) {
        await _ws?.close();
        _connecting = false;
        return;
      }

      state = state.copyWith(isConnected: true);
      _ws!.messages.listen(
        _handleMessage,
        onError: (_) => _onDisconnected(),
        onDone: _onDisconnected,
      );

      _pingTimer?.cancel();
      _pingTimer = Timer.periodic(const Duration(seconds: 25), (_) {
        sendEvent('ping', {});
      });
    } catch (_) {
      _onDisconnected();
    } finally {
      _connecting = false;
    }
  }

  void _onDisconnected() {
    if (_disposed) return;
    state = state.copyWith(isConnected: false);
    _pingTimer?.cancel();
    _reconnectTimer?.cancel();
    _reconnectTimer = Timer(const Duration(seconds: 3), () => connect());
  }

  void _handleMessage(String raw) {
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic>) return;
      final type = decoded['type']?.toString() ?? '';
      final payload = decoded['payload'];

      if (decoded['clients'] is Map) {
        state = state.copyWith(
          clients: Map<String, dynamic>.from(decoded['clients'] as Map),
        );
      }

      if (type == 'sync_connected' && payload is Map) {
        final p = Map<String, dynamic>.from(payload);
        state = state.copyWith(
          isConnected: true,
          llamaStatus: p['llama_status'] is Map
              ? Map<String, dynamic>.from(p['llama_status'] as Map)
              : state.llamaStatus,
          clients: p['clients'] is Map
              ? Map<String, dynamic>.from(p['clients'] as Map)
              : state.clients,
          twinState: p['twin_state'] is Map
              ? Map<String, dynamic>.from(p['twin_state'] as Map)
              : state.twinState,
          lastSimulation: p['last_simulation'] is Map
              ? Map<String, dynamic>.from(p['last_simulation'] as Map)
              : state.lastSimulation,
          dbMode: p['db_mode']?.toString() ?? state.dbMode,
        );
      } else if (type == 'clients_updated' && payload is Map) {
        state = state.copyWith(clients: Map<String, dynamic>.from(payload));
      } else if (type == 'twin_state_updated' && payload is Map) {
        state = state.copyWith(twinState: Map<String, dynamic>.from(payload));
      } else if (type == 'simulation_completed' && payload is Map) {
        state = state.copyWith(lastSimulation: Map<String, dynamic>.from(payload));
      }

      if (!_events.isClosed) {
        _events.add(decoded);
      }
    } catch (_) {}
  }

  void sendEvent(String type, Map<String, dynamic> payload) {
    final msg = jsonEncode({
      'type': type,
      'payload': payload,
      'source': 'app',
    });
    _ws?.send(msg);
  }

  Future<void> sendTwinUpdate(Map<String, dynamic> patch) async {
    final merged = Map<String, dynamic>.from(state.twinState)..addAll(patch);
    state = state.copyWith(twinState: merged);
    if (state.isConnected && _ws != null) {
      sendEvent('twin_update', patch);
    } else {
      try {
        await _apiClient.post('/sync/twin', data: {...patch, 'source': 'app'});
      } catch (_) {}
    }
  }

  Future<void> reconnect() async {
    _reconnectTimer?.cancel();
    await _ws?.close();
    _ws = null;
    await connect();
  }

  @override
  void dispose() {
    _disposed = true;
    _reconnectTimer?.cancel();
    _pingTimer?.cancel();
    _ws?.close();
    _events.close();
    super.dispose();
  }
}

final realtimeSyncProvider =
    StateNotifierProvider<RealtimeSyncService, SyncState>((ref) {
  return RealtimeSyncService(ref.read(apiClientProvider));
});
