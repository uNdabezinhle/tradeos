import 'dart:async';
import 'dart:convert';

import 'package:web_socket_channel/web_socket_channel.dart';

import 'api_client.dart';

/// WebSocket feed: tick notifications for all of the user's bots (ADR-007),
/// plus opt-in live streams (snapshot + quotes) for bots passed to [subscribe].
class FeedSocket {
  FeedSocket(this.api);

  final ApiClient api;
  WebSocketChannel? _channel;
  StreamSubscription? _sub;
  final _controller = StreamController<Map<String, dynamic>>.broadcast();
  Timer? _reconnect;
  int _attempt = 0;
  final Set<String> _subscriptions = {};

  /// True between the server's "connected" frame and a drop.
  bool connected = false;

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
            if (data['type'] == 'connected') {
              connected = true;
              // Re-subscribe after every (re)connect so live views resume
              for (final id in _subscriptions) {
                _send({'type': 'subscribe', 'bot_id': id});
              }
            }
            if (!_controller.isClosed) _controller.add(data);
          } catch (_) {}
        },
        onError: (_) => _dropped(),
        onDone: () => _dropped(),
      );
    } catch (_) {
      _scheduleReconnect();
    }
  }

  void _dropped() {
    connected = false;
    if (!_controller.isClosed) _controller.add({'type': 'disconnected'});
    _scheduleReconnect();
  }

  void _send(Map<String, dynamic> message) {
    try {
      _channel?.sink.add(jsonEncode(message));
    } catch (_) {}
  }

  /// Start the live stream for [botId] (snapshot, then quotes and ticks).
  void subscribe(String botId) {
    _subscriptions.add(botId);
    if (connected) _send({'type': 'subscribe', 'bot_id': botId});
  }

  void unsubscribe(String botId) {
    _subscriptions.remove(botId);
    if (connected) _send({'type': 'unsubscribe', 'bot_id': botId});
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
    connected = false;
    if (!reconnect) _attempt = 0;
  }

  void dispose() {
    disconnect(reconnect: false);
    _controller.close();
  }
}
