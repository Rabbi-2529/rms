// Live events of a branch over the server's websocket (/ws/branch/<id>/): new and changed kitchen
// tickets, orders and tables. Reconnects by itself, waiting a little longer each time (up to 30 s).
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'api.dart';

class Live {
  Live(this.api, this.branchId, {required this.onEvent, this.onState});

  final Api api;
  final int branchId;

  /// Every message: {"event": "kot.created", "data": {...}}.
  final void Function(Map<String, dynamic> message) onEvent;

  /// true when connected, false when the connection is lost (it keeps trying).
  final void Function(bool connected)? onState;

  WebSocket? _ws;
  Timer? _ping;
  Timer? _retry;
  bool _stopped = false;
  int _failures = 0;

  bool get connected => _ws != null;

  void start() {
    _stopped = false;
    unawaited(_open());
  }

  void stop() {
    _stopped = true;
    _retry?.cancel();
    _ping?.cancel();
    _ws?.close();
    _ws = null;
  }

  Uri _uri(String token) {
    final base = Uri.parse(api.store.server);
    final path = '${base.path.replaceAll(RegExp(r'/+$'), '')}/ws/branch/$branchId/';
    return base.replace(scheme: base.scheme == 'https' ? 'wss' : 'ws', path: path, queryParameters: {'token': token});
  }

  Future<void> _open() async {
    if (_stopped) return;
    final token = api.store.access;
    if (token == null) return;
    try {
      // the server only takes live connections that name a site it serves (browsers always do)
      final server = Uri.parse(api.store.server);
      final ws = await WebSocket.connect(
        _uri(token).toString(),
        headers: {'Origin': server.origin},
      ).timeout(const Duration(seconds: 10));
      if (_stopped) {
        await ws.close();
        return;
      }
      _ws = ws;
      _failures = 0;
      onState?.call(true);
      _ping = Timer.periodic(const Duration(seconds: 25), (_) => ws.add(jsonEncode({'type': 'ping'})));
      var closed = false;
      void lost() {
        if (closed) return;
        closed = true;
        _lost();
      }

      ws.listen(
        (m) {
          try {
            final d = jsonDecode(m as String);
            if (d is Map) onEvent(Map<String, dynamic>.from(d));
          } catch (_) {
            // not a message we know
          }
        },
        onDone: lost,
        onError: (_) => lost(),
        cancelOnError: true,
      );
    } catch (_) {
      _lost();
    }
  }

  Future<void> _lost() async {
    _ping?.cancel();
    _ws = null;
    onState?.call(false);
    if (_stopped) return;
    _failures++;
    // the server refuses an expired sign-in; a normal request renews it
    if (_failures >= 2) {
      try {
        await api.get('/auth/me/');
      } catch (_) {
        // offline or signed out: the next try will tell
      }
    }
    final wait = Duration(milliseconds: min(30000, 1000 * pow(2, min(_failures, 5)).toInt()));
    _retry?.cancel();
    _retry = Timer(wait, () => unawaited(_open()));
  }
}
