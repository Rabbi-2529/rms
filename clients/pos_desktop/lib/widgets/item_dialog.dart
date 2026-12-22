import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

import '../cart.dart';

/// Size, extras, quantity and kitchen note for one menu item. Returns the line, or null when cancelled.
Future<Line?> showItemDialog(BuildContext context, Map<String, dynamic> item) {
  return showDialog<Line>(
    context: context,
    builder: (_) => _ItemDialog(item: item),
  );
}

class _ItemDialog extends StatefulWidget {
  const _ItemDialog({required this.item});

  final Map<String, dynamic> item;

  @override
  State<_ItemDialog> createState() => _ItemDialogState();
}

class _ItemDialogState extends State<_ItemDialog> {
  late final List<Map<String, dynamic>> variants = ((widget.item['variants'] as List?) ?? const [])
      .map((e) => Map<String, dynamic>.from(e as Map))
      .toList();
  late final List<Map<String, dynamic>> groups = ((widget.item['modifier_groups'] as List?) ?? const [])
      .map((e) => Map<String, dynamic>.from(e as Map))
      .toList();
  Map<String, dynamic>? variant;
  final Map<int, Set<int>> picked = {}; // group id → modifier ids
  int qty = 1;
  final notes = TextEditingController();
  String? error;

  @override
  void initState() {
    super.initState();
    if (variants.isNotEmpty) variant = variants.first;
  }

  List<Map<String, dynamic>> mods(Map<String, dynamic> g) =>
      ((g['modifiers'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  Line get built => Line(
    item: widget.item,
    variant: variant,
    mods: [
      for (final g in groups)
        for (final m in mods(g))
          if (picked[g['id']]?.contains(m['id']) ?? false) m,
    ],
    quantity: qty,
    notes: notes.text.trim(),
  );

  void toggle(Map<String, dynamic> g, Map<String, dynamic> m) {
    final set = picked.putIfAbsent(g['id'] as int, () => <int>{});
    final max = (g['max_select'] as int?) ?? 0;
    setState(() {
      error = null;
      if (set.contains(m['id'])) {
        set.remove(m['id']);
      } else if (max == 1) {
        set
          ..clear()
          ..add(m['id'] as int);
      } else if (max == 0 || set.length < max) {
        set.add(m['id'] as int);
      } else {
        error = '${g['name']}: choose at most $max.';
      }
    });
  }

  void submit() {
    for (final g in groups) {
      final min = (g['min_select'] as int?) ?? 0;
      if ((picked[g['id']]?.length ?? 0) < min) {
        setState(() => error = '${g['name']}: choose ${min == 1 ? 'one' : 'at least $min'}.');
        return;
      }
    }
    Navigator.pop(context, built);
  }

  Widget choice(String label, String price, bool on, VoidCallback tap) {
    return Semantics(
      button: true,
      selected: on,
      label: price.isEmpty ? label : '$label, $price',
      onTap: tap,
      excludeSemantics: true,
      child: InkWell(
        onTap: tap,
        borderRadius: BorderRadius.circular(10),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: on ? brandLight : Colors.white,
            borderRadius: BorderRadius.circular(10),
            border: Border.all(color: on ? brand : line, width: on ? 2 : 1),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                label,
                style: TextStyle(fontWeight: FontWeight.w600, color: on ? brand : ink),
              ),
              if (price.isNotEmpty) Text(price, style: const TextStyle(fontSize: 12, color: muted)),
            ],
          ),
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return CallbackShortcuts(
      bindings: {const SingleActivator(LogicalKeyboardKey.enter, control: true): submit},
      child: AlertDialog(
        title: Text('${widget.item['name']}'),
        content: SizedBox(
          width: 480,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                if (variants.isNotEmpty) ...[
                  const Text(
                    'Size',
                    style: TextStyle(fontWeight: FontWeight.w700, color: muted, fontSize: 12.5),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final v in variants)
                        choice('${v['name']}', money(v['price']), variant?['id'] == v['id'], () => setState(() => variant = v)),
                    ],
                  ),
                  const SizedBox(height: 16),
                ],
                for (final g in groups) ...[
                  Text(
                    '${g['name']}  ·  ${(g['min_select'] ?? 0) > 0 ? 'required' : 'optional'}'
                    '${(g['max_select'] ?? 0) > 1 ? ', up to ${g['max_select']}' : ''}',
                    style: const TextStyle(fontWeight: FontWeight.w700, color: muted, fontSize: 12.5),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      for (final m in mods(g))
                        choice(
                          '${m['name']}',
                          num2(m['price']) > 0 ? '+ ${money(m['price'])}' : '',
                          picked[g['id']]?.contains(m['id']) ?? false,
                          () => toggle(g, m),
                        ),
                    ],
                  ),
                  const SizedBox(height: 16),
                ],
                TextField(
                  controller: notes,
                  decoration: const InputDecoration(labelText: 'Note for the kitchen (optional)'),
                ),
                const SizedBox(height: 14),
                Row(
                  children: [
                    IconButton.outlined(onPressed: qty > 1 ? () => setState(() => qty--) : null, icon: const Icon(Icons.remove)),
                    SizedBox(
                      width: 48,
                      child: Text(
                        '$qty',
                        textAlign: TextAlign.center,
                        style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w700),
                      ),
                    ),
                    IconButton.outlined(onPressed: () => setState(() => qty++), icon: const Icon(Icons.add)),
                    const Spacer(),
                    Text(
                      money(built.total, sign: true),
                      style: const TextStyle(fontSize: 18, fontWeight: FontWeight.w800, color: ink),
                    ),
                  ],
                ),
                if (error != null) ...[const SizedBox(height: 10), Text(error!, style: const TextStyle(color: bad))],
              ],
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: submit, child: const Text('Add to order')),
        ],
      ),
    );
  }
}
