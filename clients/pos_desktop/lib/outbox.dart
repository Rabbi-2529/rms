// Orders taken while the server could not be reached. Each keeps its own id (client_ref),
// so sending it twice never makes two orders; a payment is only sent for what is still due.
import 'dart:math';

import 'package:rms_shared/rms_shared.dart';

import 'cart.dart';

String newRef() {
  final r = Random.secure();
  final hex = List.generate(16, (_) => r.nextInt(256).toRadixString(16).padLeft(2, '0')).join();
  return 'pos-$hex';
}

class Outbox {
  Outbox(this.store, this.api);

  final Store store;
  final Api api;
  bool _busy = false;

  List<Map<String, dynamic>> get entries => store.outbox;
  int get count => entries.length;
  int get failed => entries.where((e) => e['error'] != null).length;

  /// Saves an order taken offline. Returns the saved entry.
  Future<Map<String, dynamic>> add({
    required String orderType,
    int? table,
    String? tableName,
    required List<Line> lines,
    required Map<String, dynamic> customer,
    required bool sendToKitchen,
    Map<String, dynamic>? payment,
    required double total,
  }) async {
    final entry = <String, dynamic>{
      'ref': newRef(),
      'label': 'OFF-${store.nextOfflineNumber().toString().padLeft(4, '0')}',
      'created_at': DateTime.now().toIso8601String(),
      'branch': store.branchId,
      'order_type': orderType,
      'table': table,
      'table_name': tableName,
      'lines': lines.map((l) => l.toJson()).toList(),
      'customer': customer,
      'send_to_kitchen': sendToKitchen,
      'payment': payment,
      'total': total,
    };
    store.outbox = [...store.outbox, entry];
    await store.save();
    return entry;
  }

  Future<void> remove(String ref) async {
    store.outbox = store.outbox.where((e) => e['ref'] != ref).toList();
    await store.save();
  }

  Future<void> _update(String ref, Map<String, dynamic> changes) async {
    store.outbox = store.outbox.map((e) => e['ref'] == ref ? {...e, ...changes} : e).toList();
    await store.save();
  }

  /// Sends what it can. Returns how many orders reached the server.
  Future<int> sync() async {
    if (_busy || store.outbox.isEmpty) return 0;
    _busy = true;
    var done = 0;
    try {
      for (final e in store.outbox) {
        if (e['branch'] != store.branchId) continue; // saved in another branch: sent when that branch is chosen
        try {
          await _send(e);
          await remove(e['ref'] as String);
          done++;
        } on ApiError catch (err) {
          if (err.offline) break; // still no connection: try again later
          await _update(e['ref'] as String, {'error': err.message});
        }
      }
    } finally {
      _busy = false;
    }
    return done;
  }

  Future<void> _send(Map<String, dynamic> e) async {
    var orderId = e['order_id'] as int?;
    if (orderId == null) {
      final c = Map<String, dynamic>.from((e['customer'] as Map?) ?? const {});
      final order = await api.post('/orders/', {
        'client_ref': e['ref'],
        'order_type': e['order_type'],
        'table': e['table'],
        'items': (e['lines'] as List).map((l) => Line.fromJson(Map<String, dynamic>.from(l as Map)).toApi()).toList(),
        'send_to_kitchen': e['send_to_kitchen'] == true,
        'guests': c['guests'] ?? 1,
        'customer_name': c['customer_name'] ?? '',
        'customer_phone': c['customer_phone'] ?? '',
        'delivery_address': c['delivery_address'] ?? '',
        'notes': [if ((c['notes'] ?? '').toString().isNotEmpty) c['notes'], 'Taken offline as ${e['label']}'].join(' · '),
      }) as Map;
      orderId = order['id'] as int;
      await _update(e['ref'] as String, {'order_id': orderId, 'number': order['number'], 'error': null});
    }
    final pay = e['payment'] as Map?;
    if (pay != null) {
      final order = await api.get('/orders/$orderId/') as Map;
      final due = double.tryParse('${order['due_amount']}') ?? 0;
      // paid in full at the counter: settle the server's bill (its VAT may differ a little from the estimate)
      final amount = pay['full'] == true ? due : min(due, double.tryParse('${pay['amount']}') ?? 0);
      if (amount > 0.004) {
        await api.post('/orders/$orderId/pay/', {
          'payment_method': pay['payment_method'],
          'amount': amount.toStringAsFixed(2),
          if (pay['reference'] != null && '${pay['reference']}'.isNotEmpty) 'reference': pay['reference'],
        });
      }
    }
  }
}
