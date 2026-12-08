import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

/// Resolves API host for Android emulator / desktop / web.
String defaultApiBase() {
  const fromEnv = String.fromEnvironment('TRADEOS_API', defaultValue: '');
  if (fromEnv.isNotEmpty) return fromEnv;
  if (kIsWeb) return 'http://127.0.0.1:8000';
  // Android emulator reaches host via 10.0.2.2; desktop/iOS use loopback.
  try {
    if (defaultTargetPlatform == TargetPlatform.android) {
      return 'http://10.0.2.2:8000';
    }
  } catch (_) {}
  return 'http://127.0.0.1:8000';
}

class ApiException implements Exception {
  ApiException(this.statusCode, this.body);
  final int statusCode;
  final dynamic body;

  String get message {
    if (body is Map && body['detail'] != null) return body['detail'].toString();
    if (body is Map) return body.toString();
    return body?.toString() ?? 'Request failed ($statusCode)';
  }

  @override
  String toString() => message;
}

class ApiClient {
  ApiClient({String? baseUrl, http.Client? client})
      : baseUrl = baseUrl ?? defaultApiBase(),
        _client = client ?? http.Client();

  final String baseUrl;
  final http.Client _client;
  String? accessToken;
  String? refreshToken;

  /// Set when signed in with Keycloak: refreshes against the identity
  /// provider instead of the legacy `/auth/refresh/` endpoint.
  Future<bool> Function()? refreshOverride;

  Uri _uri(String path) {
    final p = path.startsWith('/') ? path : '/$path';
    return Uri.parse('$baseUrl$p');
  }

  Map<String, String> _headers({bool auth = true}) {
    final h = <String, String>{'Content-Type': 'application/json', 'Accept': 'application/json'};
    if (auth && accessToken != null) {
      h['Authorization'] = 'Bearer $accessToken';
    }
    return h;
  }

  Future<dynamic> get(String path, {bool auth = true}) async {
    final res = await _client.get(_uri(path), headers: _headers(auth: auth));
    // CSV / text export
    final ct = res.headers['content-type'] ?? '';
    if (ct.contains('text/csv') && res.statusCode < 400) {
      return res.body;
    }
    return _handle(res, auth: auth, retry: () => get(path, auth: auth));
  }

  Future<dynamic> post(String path, {Map<String, dynamic>? body, bool auth = true}) async {
    final res = await _client.post(
      _uri(path),
      headers: _headers(auth: auth),
      body: body == null ? null : jsonEncode(body),
    );
    return _handle(res, auth: auth, retry: () => post(path, body: body, auth: auth));
  }

  Future<dynamic> patch(String path, {Map<String, dynamic>? body}) async {
    final res = await _client.patch(
      _uri(path),
      headers: _headers(),
      body: body == null ? null : jsonEncode(body),
    );
    return _handle(res, retry: () => patch(path, body: body));
  }

  Future<dynamic> delete(String path) async {
    final res = await _client.delete(_uri(path), headers: _headers());
    return _handle(res, retry: () => delete(path));
  }

  Future<dynamic> _handle(
    http.Response res, {
    bool auth = true,
    Future<dynamic> Function()? retry,
  }) async {
    if (res.statusCode == 401 && auth && refreshToken != null && retry != null) {
      final ok = await tryRefresh();
      if (ok) return retry();
    }
    dynamic decoded;
    if (res.body.isNotEmpty) {
      try {
        decoded = jsonDecode(res.body);
      } catch (_) {
        decoded = res.body;
      }
    }
    if (res.statusCode >= 400) {
      throw ApiException(res.statusCode, decoded);
    }
    return decoded;
  }

  bool _refreshing = false;

  Future<bool> tryRefresh() async {
    if (refreshToken == null) return false;
    if (_refreshing) return false;
    _refreshing = true;
    final override = refreshOverride;
    if (override != null) {
      try {
        return await override();
      } finally {
        _refreshing = false;
      }
    }
    try {
      final res = await _client.post(
        _uri('/api/v1/auth/refresh/'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'refresh': refreshToken}),
      );
      if (res.statusCode >= 400) {
        accessToken = null;
        return false;
      }
      final data = jsonDecode(res.body) as Map<String, dynamic>;
      accessToken = data['access'] as String?;
      if (data['refresh'] != null) refreshToken = data['refresh'] as String?;
      return accessToken != null;
    } catch (_) {
      return false;
    } finally {
      _refreshing = false;
    }
  }
}
