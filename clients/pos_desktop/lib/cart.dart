// Lines rung up on this computer that are not on the server yet.

/// One menu item with its size, extras, quantity and note.
class Line {
  Line({required this.item, this.variant, List<Map<String, dynamic>>? mods, this.quantity = 1, this.notes = ''})
    : mods = mods ?? [];

  final Map<String, dynamic> item;
  final Map<String, dynamic>? variant;
  final List<Map<String, dynamic>> mods;
  int quantity;
  String notes;

  double get unitPrice {
    final base = double.tryParse('${(variant ?? item)['price']}') ?? 0;
    return base + mods.fold<double>(0, (s, m) => s + (double.tryParse('${m['price']}') ?? 0));
  }

  double get total => unitPrice * quantity;

  String get title => variant == null ? '${item['name']}' : '${item['name']} (${variant!['name']})';

  String get detail => [...mods.map((m) => '+ ${m['name']}'), if (notes.isNotEmpty) '“$notes”'].join('  ');

  /// Same item, size and extras, no note: one line with a bigger quantity.
  bool sameAs(Line o) =>
      notes.isEmpty &&
      o.notes.isEmpty &&
      item['id'] == o.item['id'] &&
      variant?['id'] == o.variant?['id'] &&
      (mods.map((m) => m['id']).toList()..sort()).join(',') == (o.mods.map((m) => m['id']).toList()..sort()).join(',');

  /// What the server's order API expects.
  Map<String, dynamic> toApi() => {
    'menu_item': item['id'],
    'variant': variant?['id'],
    'modifiers': mods.map((m) => m['id']).toList(),
    'quantity': quantity,
    'notes': notes,
  };

  /// Saved with offline orders, so receipts can be printed and the order rebuilt.
  Map<String, dynamic> toJson() => {
    'item': {'id': item['id'], 'name': item['name'], 'price': item['price']},
    'variant': variant == null ? null : {'id': variant!['id'], 'name': variant!['name'], 'price': variant!['price']},
    'mods': mods.map((m) => {'id': m['id'], 'name': m['name'], 'price': m['price']}).toList(),
    'quantity': quantity,
    'notes': notes,
  };

  static Line fromJson(Map<String, dynamic> j) => Line(
    item: Map<String, dynamic>.from(j['item'] as Map),
    variant: j['variant'] == null ? null : Map<String, dynamic>.from(j['variant'] as Map),
    mods: ((j['mods'] as List?) ?? const []).map((m) => Map<String, dynamic>.from(m as Map)).toList(),
    quantity: j['quantity'] as int,
    notes: (j['notes'] as String?) ?? '',
  );
}

/// Bill estimate for lines not yet on the server (the server works out the real bill).
class Estimate {
  Estimate(List<Line> lines, Map<String, dynamic>? settings, {required bool dineIn}) {
    subtotal = lines.fold(0, (s, l) => s + l.total);
    final sc = double.tryParse('${settings?['service_charge_rate'] ?? 0}') ?? 0;
    final scDineOnly = settings?['service_charge_dine_in_only'] != false;
    service = (dineIn || !scDineOnly) ? subtotal * sc / 100 : 0;
    final vat = double.tryParse('${settings?['default_tax_rate'] ?? 0}') ?? 0;
    tax = subtotal * vat / 100;
    total = subtotal + service + tax;
  }

  late final double subtotal;
  late final double service;
  late final double tax;
  late final double total;
}
