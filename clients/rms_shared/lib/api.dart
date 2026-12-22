// Talks to the RMS server's REST API (the same one the web panel uses).
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'store.dart';

class ApiError implements Exception {
  ApiError(this.message, this.status, [this.data]);

  /// No answer from the server (no network, server down, time-out).
  ApiError.offline() : message = 'No connection to the server.', status = 0, data = null;

  final String message;
  final int status;
  final Object? data;

  bool get offline => status == 0;

  @override
  String toString() => message;
}

/// The first readable message in a Django REST framework error body.
String errorText(Object? data, int status) {
  String? first(Object? v) {
    if (v is String) return v;
    if (v is List && v.isNotEmpty) return first(v.first);
    if (v is Map) {
      if (v['detail'] != null) return first(v['detail']);
      if (v['non_field_errors'] != null) return first(v['non_field_errors']);
      for (final e in v.entries) {
        final m = first(e.value);
        if (m != null) {
          final field = e.key.toString().replaceAll('_', ' ');
          return field == 'detail' ? m : '${field[0].toUpperCase()}${field.substring(1)}: $m';
        }
      }
    }
    return null;
  }

  return first(data) ?? (status >= 500 ? 'The server had a problem ($status).' : 'Request failed ($status).');
}

class Api {
  Api(this.store);

  final Store store;
  final HttpClient _http = HttpClient()..connectionTimeout = const Duration(seconds: 6);

  /// Called when the sign-in has ended and cannot be renewed.
  void Function()? onSignedOut;

  /// Called with true/false whenever the server answers or cannot be reached.
  void Function(bool online)? onReachable;

  Future<dynamic> get(String path, {Map<String, String>? query}) => send('GET', path, query: query);
  Future<dynamic> post(String path, [Object? body]) => send('POST', path, body: body ?? const {});
  Future<dynamic> patch(String path, Object body) => send('PATCH', path, body: body);

  /// Every row of a list, following the pages.
  Future<List<Map<String, dynamic>>> all(String path, {Map<String, String>? query}) async {
    final out = <Map<String, dynamic>>[];
    for (var page = 1; page < 50; page++) {
      final data = await get(path, query: {...?query, 'page': '$page'});
      if (data is List) return data.map((e) => Map<String, dynamic>.from(e as Map)).toList();
      final m = data as Map;
      out.addAll((m['results'] as List).map((e) => Map<String, dynamic>.from(e as Map)));
      if (m['next'] == null) break;
    }
    return out;
  }

  Future<dynamic> send(
    String method,
    String path, {
    Object? body,
    Map<String, String>? query,
    bool auth = true,
    bool retry = true,
  }) async {
    var uri = Uri.parse('${store.server}/api$path');
    if (query != null && query.isNotEmpty) {
      uri = uri.replace(queryParameters: {...uri.queryParameters, ...query});
    }
    int code;
    String text;
    try {
      final req = await _http.openUrl(method, uri).timeout(const Duration(seconds: 10));
      req.headers.set(HttpHeaders.acceptHeader, 'application/json');
      final token = store.access;
      if (auth && token != null) req.headers.set(HttpHeaders.authorizationHeader, 'Bearer $token');
      // staff of one branch are tied to it on the server; the others say which branch they work in
      if (auth && store.user?['branch'] == null && store.branchId != null) {
        req.headers.set('X-Branch-ID', '${store.branchId}');
      }
      if (body != null) {
        final bytes = utf8.encode(jsonEncode(body));
        req.headers.contentType = ContentType.json;
        req.contentLength = bytes.length; // some servers (Daphne) read a body without a length as empty
        req.add(bytes);
      }
      final res = await req.close().timeout(const Duration(seconds: 25));
      code = res.statusCode;
      text = await res.transform(utf8.decoder).join();
    } on SocketException {
      onReachable?.call(false);
      throw ApiError.offline();
    } on TimeoutException {
      onReachable?.call(false);
      throw ApiError.offline();
    } on HttpException {
      onReachable?.call(false);
      throw ApiError.offline();
    } on HandshakeException {
      onReachable?.call(false);
      throw ApiError('The server\'s security certificate was not accepted.', 0);
    }
    onReachable?.call(true);
    if (code == 401 && auth && retry && await _renew()) {
      return send(method, path, body: body, query: query, auth: auth, retry: false);
    }
    if (code == 401 && auth) {
      store.signOut();
      await store.save();
      onSignedOut?.call();
      throw ApiError('Your sign-in has ended. Please sign in again.', 401);
    }
    Object? data;
    if (text.isNotEmpty) {
      try {
        data = jsonDecode(text);
      } catch (_) {
        data = text.length > 200 ? '${text.substring(0, 200)}…' : text;
      }
    }
    if (code >= 400) throw ApiError(errorText(data, code), code, data);
    return data;
  }

  /// Gets a new access token with the refresh token. false when the sign-in has ended.
  Future<bool> renew() => _renew();

  Future<bool>? _renewing;

  Future<bool> _renew() {
    return _renewing ??= () async {
      try {
        final r = store.refresh;
        if (r == null) return false;
        final data = await send('POST', '/auth/refresh/', body: {'refresh': r}, auth: false, retry: false) as Map;
        store.setTokens(data['access'] as String, data['refresh'] as String?);
        await store.save();
        return true;
      } catch (_) {
        return false;
      } finally {
        _renewing = null;
      }
    }();
  }

  Future<void> signOut() async {
    final r = store.refresh;
    if (r != null) {
      try {
        await send('POST', '/auth/logout/', body: {'refresh': r});
      } catch (_) {
        // signing out on this computer still goes ahead
      }
    }
    store.signOut();
    await store.save();
  }
}
