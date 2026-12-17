import 'lan_discovery_stub.dart'
    if (dart.library.io) 'lan_discovery_io.dart' as impl;

Future<List<String>> discoverLanApiUrls() => impl.discoverLanApiUrls();
