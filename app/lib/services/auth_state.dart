import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api_client.dart';

class AuthState extends ChangeNotifier {
  AuthState({ApiClient? api, FlutterSecureStorage? storage})
      : api = api ?? ApiClient(),
        _storage = storage ?? const FlutterSecureStorage();

  final ApiClient api;
  final FlutterSecureStorage _storage;

  Map<String, dynamic>? user;
  bool loading = true;
  String? error;
  bool needsTotp = false;

  /// Used by Settings after TOTP confirm so UI rebuilds.
  void setUser(Map<String, dynamic>? value) {
    user = value;
    notifyListeners();
  }

  bool get isAuthenticated => api.accessToken != null && user != null;

  Future<void> bootstrap() async {
    loading = true;
    notifyListeners();
    try {
      api.accessToken = await _storage.read(key: 'access');
      api.refreshToken = await _storage.read(key: 'refresh');
      if (api.accessToken != null) {
        try {
          user = Map<String, dynamic>.from(await api.get('/api/v1/auth/me/'));
          await _persist();
        } catch (_) {
          // Silent refresh once on cold start (E2-04)
          final ok = await api.tryRefresh();
          if (ok) {
            await _persist();
            try {
              user = Map<String, dynamic>.from(await api.get('/api/v1/auth/me/'));
            } catch (_) {
              await logout();
            }
          } else {
            await logout();
          }
        }
      }
    } finally {
      loading = false;
      notifyListeners();
    }
  }

  Future<void> _persist() async {
    if (api.accessToken != null) {
      await _storage.write(key: 'access', value: api.accessToken);
    }
    if (api.refreshToken != null) {
      await _storage.write(key: 'refresh', value: api.refreshToken);
    }
  }

  Future<void> register({
    required String email,
    required String password,
    String fullName = '',
    String country = 'ZA',
  }) async {
    error = null;
    needsTotp = false;
    notifyListeners();
    try {
      await api.post(
        '/api/v1/auth/register/',
        auth: false,
        body: {
          'email': email,
          'password': password,
          'full_name': fullName,
          'country': country,
        },
      );
      await login(email: email, password: password);
    } on ApiException catch (e) {
      error = e.message;
      notifyListeners();
      rethrow;
    }
  }

  Future<void> login({
    required String email,
    required String password,
    String? totp,
  }) async {
    error = null;
    notifyListeners();
    try {
      final body = <String, dynamic>{
        'email': email,
        'password': password,
      };
      if (totp != null && totp.isNotEmpty) body['totp'] = totp;
      final data = await api.post('/api/v1/auth/login/', auth: false, body: body);
      api.accessToken = data['access'] as String?;
      api.refreshToken = data['refresh'] as String?;
      user = Map<String, dynamic>.from(data['user'] as Map);
      needsTotp = false;
      await _persist();
      notifyListeners();
    } on ApiException catch (e) {
      // Server asks for TOTP field
      if (e.body is Map && (e.body as Map).containsKey('totp')) {
        needsTotp = true;
        error = null;
      } else {
        error = e.message;
        needsTotp = false;
      }
      notifyListeners();
      rethrow;
    }
  }

  Future<void> logout() async {
    api.accessToken = null;
    api.refreshToken = null;
    user = null;
    await _storage.deleteAll();
    notifyListeners();
  }
}
