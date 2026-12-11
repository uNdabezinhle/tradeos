import 'package:firebase_core/firebase_core.dart';
import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';

import 'api_client.dart';

/// Firebase config comes from --dart-define at build time. Without it push is
/// simply off; nothing else in the app depends on Firebase.
const _apiKey = String.fromEnvironment('FIREBASE_API_KEY');
const _appId = String.fromEnvironment('FIREBASE_APP_ID');
const _senderId = String.fromEnvironment('FIREBASE_MESSAGING_SENDER_ID');
const _projectId = String.fromEnvironment('FIREBASE_PROJECT_ID');
const _vapidKey = String.fromEnvironment('FIREBASE_VAPID_KEY');

class PushService {
  static bool _started = false;

  static bool get available => _apiKey.isNotEmpty && _appId.isNotEmpty && _projectId.isNotEmpty;

  static String get _platform {
    if (kIsWeb) return 'web';
    return defaultTargetPlatform == TargetPlatform.iOS || defaultTargetPlatform == TargetPlatform.macOS
        ? 'ios'
        : 'android';
  }

  /// Ask permission, get this device's token and register it with the API.
  /// Safe to call on every launch; failures are ignored (push stays off).
  static Future<bool> register(ApiClient api) async {
    if (!available) return false;
    try {
      if (!_started) {
        await Firebase.initializeApp(
          options: const FirebaseOptions(
            apiKey: _apiKey,
            appId: _appId,
            messagingSenderId: _senderId,
            projectId: _projectId,
          ),
        );
        _started = true;
      }
      final messaging = FirebaseMessaging.instance;
      final settings = await messaging.requestPermission();
      if (settings.authorizationStatus == AuthorizationStatus.denied) return false;
      final token = await messaging.getToken(vapidKey: kIsWeb && _vapidKey.isNotEmpty ? _vapidKey : null);
      if (token == null) return false;
      await _send(api, token);
      messaging.onTokenRefresh.listen((t) => _send(api, t));
      return true;
    } catch (e) {
      debugPrint('Push setup skipped: $e');
      return false;
    }
  }

  static Future<void> _send(ApiClient api, String token) async {
    try {
      await api.post('/api/v1/notifications/push/devices/', body: {
        'token': token,
        'platform': _platform,
        'label': kIsWeb ? 'Browser' : defaultTargetPlatform.name,
      });
    } catch (e) {
      debugPrint('Push token upload failed: $e');
    }
  }
}
