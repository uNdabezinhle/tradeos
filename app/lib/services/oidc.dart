import 'dart:convert';
import 'dart:math';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_web_auth_2/flutter_web_auth_2.dart';
import 'package:http/http.dart' as http;

/// Keycloak settings served by `GET /api/v1/auth/config/`.
class KeycloakConfig {
  KeycloakConfig({
    required this.issuer,
    required this.clientId,
    this.scopes = const ['openid', 'profile', 'email'],
  });

  factory KeycloakConfig.fromJson(Map<String, dynamic> json) => KeycloakConfig(
        issuer: json['issuer'].toString(),
        clientId: json['client_id'].toString(),
        scopes: ((json['scopes'] as List?) ?? const ['openid', 'profile', 'email'])
            .map((s) => s.toString())
            .toList(),
      );

  final String issuer;
  final String clientId;
  final List<String> scopes;

  String get _oidc => '$issuer/protocol/openid-connect';
  Uri get authorizeEndpoint => Uri.parse('$_oidc/auth');
  Uri get registrationEndpoint => Uri.parse('$_oidc/registrations');
  Uri get tokenEndpoint => Uri.parse('$_oidc/token');
  Uri get logoutEndpoint => Uri.parse('$_oidc/logout');
}

class TokenSet {
  TokenSet({required this.accessToken, this.refreshToken, this.idToken});

  factory TokenSet.fromJson(Map<String, dynamic> json) => TokenSet(
        accessToken: json['access_token'] as String,
        refreshToken: json['refresh_token'] as String?,
        idToken: json['id_token'] as String?,
      );

  final String accessToken;
  final String? refreshToken;
  final String? idToken;
}

class OidcException implements Exception {
  OidcException(this.message);
  final String message;

  @override
  String toString() => message;
}

/// Authorization code + PKCE (S256) against Keycloak, for every platform.
///
/// * Web: popup to Keycloak, back to `/auth.html` on the app's own origin.
/// * Android / iOS / macOS: system browser, back to `tradeos://callback`.
/// * Windows / Linux: loopback `http://localhost:3000/auth.html`.
class OidcClient {
  OidcClient(this.config, {http.Client? httpClient}) : _http = httpClient ?? http.Client();

  final KeycloakConfig config;
  final http.Client _http;

  static const _mobileRedirect = 'tradeos://callback';
  static const _desktopOrigin = 'http://localhost:3000';

  static bool get _isLoopbackDesktop =>
      !kIsWeb &&
      (defaultTargetPlatform == TargetPlatform.windows ||
          defaultTargetPlatform == TargetPlatform.linux);

  String get redirectUri {
    if (kIsWeb) return '${Uri.base.origin}/auth.html';
    if (_isLoopbackDesktop) return '$_desktopOrigin/auth.html';
    return _mobileRedirect;
  }

  String get _callbackScheme {
    if (kIsWeb) return Uri.base.scheme;
    if (_isLoopbackDesktop) return _desktopOrigin;
    return 'tradeos';
  }

  static String _randomString(int length) {
    const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~';
    final rnd = Random.secure();
    return List.generate(length, (_) => chars[rnd.nextInt(chars.length)]).join();
  }

  static String challengeFor(String verifier) =>
      base64Url.encode(sha256.convert(ascii.encode(verifier)).bytes).replaceAll('=', '');

  /// Interactive sign-in. [register] opens Keycloak's sign-up page; [kcAction]
  /// runs an application-initiated action such as `CONFIGURE_TOTP`.
  Future<TokenSet> authorize({bool register = false, String? kcAction}) async {
    final verifier = _randomString(64);
    final state = _randomString(24);
    final endpoint = register ? config.registrationEndpoint : config.authorizeEndpoint;
    final url = endpoint.replace(queryParameters: {
      'client_id': config.clientId,
      'redirect_uri': redirectUri,
      'response_type': 'code',
      'scope': config.scopes.join(' '),
      'code_challenge': challengeFor(verifier),
      'code_challenge_method': 'S256',
      'state': state,
      if (kcAction != null) 'kc_action': kcAction,
    });

    final String result;
    try {
      result = await FlutterWebAuth2.authenticate(
        url: url.toString(),
        callbackUrlScheme: _callbackScheme,
      );
    } catch (_) {
      throw OidcException('Sign-in was cancelled.');
    }

    final params = Uri.parse(result).queryParameters;
    if (params['state'] != state) {
      throw OidcException('Sign-in response did not match the request. Please try again.');
    }
    final err = params['error'];
    if (err != null) {
      // e.g. kc_action cancelled by the user
      throw OidcException(params['error_description'] ?? err);
    }
    final code = params['code'];
    if (code == null) throw OidcException('No authorization code returned.');

    return _token({
      'grant_type': 'authorization_code',
      'client_id': config.clientId,
      'code': code,
      'redirect_uri': redirectUri,
      'code_verifier': verifier,
    });
  }

  /// Returns null when the refresh token is no longer valid (session ended).
  Future<TokenSet?> refresh(String refreshToken) async {
    try {
      return await _token({
        'grant_type': 'refresh_token',
        'client_id': config.clientId,
        'refresh_token': refreshToken,
      });
    } on OidcException {
      return null;
    }
  }

  /// Ends the Keycloak session (best effort).
  Future<void> logout(String? refreshToken) async {
    if (refreshToken == null) return;
    try {
      await _http.post(config.logoutEndpoint, body: {
        'client_id': config.clientId,
        'refresh_token': refreshToken,
      });
    } catch (_) {}
  }

  Future<TokenSet> _token(Map<String, String> body) async {
    final res = await _http.post(config.tokenEndpoint, body: body);
    if (res.statusCode != 200) {
      String detail = 'Sign-in failed (${res.statusCode}).';
      try {
        final data = jsonDecode(res.body) as Map<String, dynamic>;
        detail = (data['error_description'] ?? data['error'] ?? detail).toString();
      } catch (_) {}
      throw OidcException(detail);
    }
    return TokenSet.fromJson(jsonDecode(res.body) as Map<String, dynamic>);
  }
}
