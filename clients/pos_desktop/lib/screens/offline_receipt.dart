// Receipt and kitchen ticket printed while offline (the server prints the real ones once it has the order).
import 'package:rms_shared/rms_shared.dart';

import '../cart.dart';
import '../widgets/dialogs.dart';

const _w = 42;

String _row(String left, String right) {
  final space = _w - left.length - right.length;
  return space >= 1 ? '$left${' ' * space}$right' : '$left\n${' ' * (_w - right.length)}$right';
}

String _center(String s) => s.length >= _w ? s : '${' ' * ((_w - s.length) ~/ 2)}$s';

String _stamp(String iso) {
  final d = DateTime.tryParse(iso) ?? DateTime.now();
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(d.day)}/${two(d.month)}/${d.year} ${two(d.hour)}:${two(d.minute)}';
}

String offlineReceipt(
  Map<String, dynamic> entry,
  List<Line> lines,
  Estimate est,
  PaymentChoice paid,
  Map<String, dynamic>? settings,
  String branch,
  String? table,
) {
  final b = StringBuffer();
  final header = '${settings?['receipt_header'] ?? ''}'.trim();
  if (header.isNotEmpty) b.writeln(_center(header));
  if (branch.isNotEmpty) b.writeln(_center(branch));
  b.writeln('=' * _w);
  b.writeln(_row('Order ${entry['label']}', modeLabel(entry['order_type'] as String)));
  b.writeln(_row(_stamp(entry['created_at'] as String), table == null ? '' : 'Table $table'));
  b.writeln('-' * _w);
  for (final l in lines) {
    b.writeln(_row('${l.quantity} x ${l.title}', money(l.total)));
    for (final m in l.mods) {
      b.writeln('   + ${m['name']}');
    }
  }
  b.writeln('-' * _w);
  b.writeln(_row('Subtotal', money(est.subtotal)));
  if (est.service > 0) b.writeln(_row('Service charge', money(est.service)));
  if (est.tax > 0) b.writeln(_row('VAT', money(est.tax)));
  b.writeln('=' * _w);
  b.writeln(_row('TOTAL', money(est.total)));
  b.writeln(_row('Paid (${paid.method['name']})', money(paid.amount)));
  if (paid.tendered != null && paid.tendered! > paid.amount) {
    b.writeln(_row('Cash received', money(paid.tendered)));
    b.writeln(_row('Change', money(paid.tendered! - paid.amount)));
  }
  b.writeln('-' * _w);
  b.writeln(_center('Taken offline. The final bill is'));
  b.writeln(_center('on the server once it is connected.'));
  final footer = '${settings?['receipt_footer'] ?? ''}'.trim();
  if (footer.isNotEmpty) b.writeln(_center(footer));
  return b.toString();
}

String offlineKitchenTicket(Map<String, dynamic> entry, List<Line> lines, String? table) {
  final b = StringBuffer();
  b.writeln(_center('KITCHEN · ${entry['label']}'));
  b.writeln(_row(modeLabel(entry['order_type'] as String), table == null ? '' : 'Table $table'));
  b.writeln(_stamp(entry['created_at'] as String));
  b.writeln('=' * _w);
  for (final l in lines) {
    b.writeln('${l.quantity} x ${l.title}');
    for (final m in l.mods) {
      b.writeln('    + ${m['name']}');
    }
    if (l.notes.isNotEmpty) b.writeln('    NOTE: ${l.notes}');
  }
  b.writeln('=' * _w);
  b.writeln('(offline ticket)');
  return b.toString();
}

String modeLabel(String m) => const {'dine_in': 'Dine-in', 'takeaway': 'Takeaway', 'delivery': 'Delivery'}[m] ?? m;
