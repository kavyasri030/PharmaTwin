import 'dart:async';

import 'ws_client_stub.dart'
    if (dart.library.io) 'ws_client_io.dart'
    if (dart.library.html) 'ws_client_web.dart';

abstract class WsClient {
  Stream<String> get messages;
  void send(String data);
  Future<void> close();

  static Future<WsClient> connect(String url) => connectWsClient(url);
}
