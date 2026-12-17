import 'dart:async';
import 'dart:io';

import 'ws_client.dart';

class _IoWsClient implements WsClient {
  final WebSocket _socket;
  final StreamController<String> _controller = StreamController<String>.broadcast();

  _IoWsClient(this._socket) {
    _socket.listen(
      (event) {
        if (event is String && !_controller.isClosed) {
          _controller.add(event);
        }
      },
      onError: (err) {
        if (!_controller.isClosed) _controller.addError(err);
      },
      onDone: () {
        if (!_controller.isClosed) _controller.close();
      },
    );
  }

  @override
  Stream<String> get messages => _controller.stream;

  @override
  void send(String data) {
    if (_socket.readyState == WebSocket.open) {
      _socket.add(data);
    }
  }

  @override
  Future<void> close() async {
    await _socket.close();
    if (!_controller.isClosed) await _controller.close();
  }
}

Future<WsClient> connectWsClient(String url) async {
  final socket = await WebSocket.connect(url).timeout(const Duration(seconds: 5));
  socket.pingInterval = const Duration(seconds: 20);
  return _IoWsClient(socket);
}
