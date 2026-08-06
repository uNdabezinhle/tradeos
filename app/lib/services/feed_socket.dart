import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import 'api_client.dart';

/// Thin WebSocket feed — change notifications only (ADR-007).
class FeedSocket {
  FeedSocket(this.api);

  final ApiClient api;
  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  final _controller = StreamController<Map<String, dynamic>>.broadcast();
  Timer? _reconnect;
  int _attempt = 0;

  Stream<Map<String, dynamic>> get events => _controller.stream;

  String get _wsUrl {
    final base = api.baseUrl.replaceFirst('http://', 'ws://').replaceFirst('https://', 'wss://');
    final token = api.accessToken ?? '';
    return '$base/ws/feed/?token=$token';
  }

  void connect() {
    disconnect(reconnect: false);
    try {
      _channel = WebSocketChannel.connect(Uri.parse(_wsUrl));
      _sub = _channel!.stream.listen(
        (raw) {
          _attempt = 0;
          try {
            final data = jsonDecode(raw as String) as Map<String, dynamic>;
            _controller.add(data);
          } catch (_) {}
        },
        onError: (_) => _scheduleReconnect(),
        onDone: () => _scheduleReconnect(),
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void _scheduleReconnect() {
    _reconnect?.cancel();
    final delay = Duration(seconds: (1 << _attempt.clamp(0, 5)).clamp(1, 30));
    _attempt++;
    _reconnect = Timer(delay, connect);
  }

  void disconnect({bool reconnect = true}) {
    _reconnect?.cancel();
    _sub?.cancel();
    _channel?.sink.close();
    _sub = null;
    _channel = null;
    if (!reconnect) _attempt = 0;
  }

  void dispose() {
    disconnect(reconnect: false);
    _controller.close();
  }
}
