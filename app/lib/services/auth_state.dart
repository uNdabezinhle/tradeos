import 'package:flutter/foundation.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'api_client.dart';
import 'oidc.dart';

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

  /// Sign-in methods the server has switched on (`/api/v1/auth/config/`).
  bool keycloakEnabled = false;
  bool legacyAuthEnabled = true;
  OidcClient? oidc;

  /// 'keycloak' or 'legacy' for the current session.
  String provider = 'legacy';
  bool get isKeycloakSession => provider == 'keycloak';

  /// Used by Settings after TOTP confirm so UI rebuilds.
  void setUser(Map<String, dynamic>? value) {
    user = value;
    notifyListeners();
  }

  bool get isAuthenticated => api.accessToken != null && user != null;

  Future<void> _loadAuthConfig() async {
    try {
      final cfg = Map<String, dynamic>.from(
        await api.get('/api/v1/auth/config/', auth: false) as Map,
      );
      final kc = Map<String, dynamic>.from(cfg['keycloak'] as Map? ?? {});
      keycloakEnabled = kc['enabled'] == true;
      legacyAuthEnabled = cfg['legacy_auth_enabled'] != false;
      oidc = keycloakEnabled ? OidcClient(KeycloakConfig.fromJson(kc)) : null;
    } catch (_) {
      // Older servers have no config endpoint: legacy login only
      keycloakEnabled = false;
      legacyAuthEnabled = true;
      oidc = null;
    }
  }

  void _useKeycloakRefresh() {
    api.refreshOverride = () async {
      final client = oidc;
      final rt = api.refreshToken;
      if (client == null || rt == null) return false;
      final tokens = await client.refresh(rt);
      if (tokens == null) {
        api.accessToken = null;
        return false;
      }
      _applyTokens(tokens);
      await _persist();
      return true;
    };
  }

  void _applyTokens(TokenSet tokens) {
    api.accessToken = tokens.accessToken;
    if (tokens.refreshToken != null) api.refreshToken = tokens.refreshToken;
  }

  Future<void> bootstrap() async {
    loading = true;
    notifyListeners();
    try {
      await _loadAuthConfig();
      provider = await _storage.read(key: 'auth_provider') ?? 'legacy';
      if (isKeycloakSession && oidc != null) {
        _useKeycloakRefresh();
      } else {
        api.refreshOverride = null;
      }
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
    await _storage.write(key: 'auth_provider', value: provider);
  }

  /// Sign in (or sign up) with the TRADΞOS ID (Keycloak).
  Future<void> loginWithKeycloak({bool register = false}) async {
    final client = oidc;
    if (client == null) return;
    error = null;
    notifyListeners();
    try {
      final tokens = await client.authorize(register: register);
      provider = 'keycloak';
      _applyTokens(tokens);
      _useKeycloakRefresh();
      user = Map<String, dynamic>.from(await api.get('/api/v1/auth/me/') as Map);
      await _persist();
      notifyListeners();
    } on OidcException catch (e) {
      error = e.message;
      notifyListeners();
    } on ApiException catch (e) {
      // e.g. 403 "verify your email to link your existing account"
      error = e.message;
      api.accessToken = null;
      api.refreshToken = null;
      notifyListeners();
    }
  }

  /// Runs a Keycloak application-initiated action (e.g. CONFIGURE_TOTP).
  /// Returns false if the user cancelled.
  Future<bool> runAccountAction(String kcAction) async {
    final client = oidc;
    if (client == null) return false;
    try {
      final tokens = await client.authorize(kcAction: kcAction);
      _applyTokens(tokens);
      await _persist();
      return true;
    } on OidcException {
      return false;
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
      provider = 'legacy';
      api.refreshOverride = null;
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
    if (isKeycloakSession) {
      await oidc?.logout(api.refreshToken);
    } else if (api.accessToken != null) {
      // End this device's session on the server (Settings → signed-in devices)
      try {
        await api.post('/api/v1/auth/logout/');
      } catch (_) {}
    }
    provider = 'legacy';
    api.refreshOverride = null;
    api.accessToken = null;
    api.refreshToken = null;
    user = null;
    await _storage.deleteAll();
    notifyListeners();
  }
}
