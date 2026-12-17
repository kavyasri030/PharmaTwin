// ignore_for_file: avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:async';
import 'dart:html' as html;

import 'ws_client.dart';

class _WebWsClient implements WsClient {
  final html.WebSocket _socket;
  final StreamController<String> _controller = StreamController<String>.broadcast();

  _WebWsClient(this._socket) {
    _socket.onMessage.listen((event) {
      if (event.data is String && !_controller.isClosed) {
        _controller.add(event.data as String);
      }
    });
    _socket.onError.listen((event) {
      if (!_controller.isClosed) _controller.addError(event);
    });
    _socket.onClose.listen((_) {
      if (!_controller.isClosed) _controller.close();
    });
  }

  @override
  Stream<String> get messages => _controller.stream;

  @override
  void send(String data) {
    if (_socket.readyState == html.WebSocket.OPEN) {
      _socket.send(data);
    }
  }

  @override
  Future<void> close() async {
    _socket.close();
    if (!_controller.isClosed) await _controller.close();
  }
}

Future<WsClient> connectWsClient(String url) async {
  final socket = html.WebSocket(url);
  final completer = Completer<WsClient>();

  late StreamSubscription openSub;
  late StreamSubscription errSub;

  openSub = socket.onOpen.listen((_) {
    openSub.cancel();
    errSub.cancel();
    if (!completer.isCompleted) {
      completer.complete(_WebWsClient(socket));
    }
  });

  errSub = socket.onError.listen((e) {
    openSub.cancel();
    errSub.cancel();
    if (!completer.isCompleted) {
      completer.completeError(e);
    }
  });

  return completer.future.timeout(const Duration(seconds: 5));
}
