import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

// ------------------------------------------------------------------ payment

/// What the cashier chose in the payment dialog.
class PaymentChoice {
  PaymentChoice(this.method, this.amount, {this.tendered, this.reference = ''});

  final Map<String, dynamic> method;
  final double amount;
  final double? tendered;
  final String reference;

  Map<String, dynamic> toApi() => {
    'payment_method': method['id'],
    'amount': amount.toStringAsFixed(2),
    if (tendered != null) 'tendered': tendered!.toStringAsFixed(2),
    if (reference.isNotEmpty) 'reference': reference,
  };
}

Future<PaymentChoice?> showPaymentDialog(
  BuildContext context, {
  required String title,
  required double total,
  required double paid,
  required List<Map<String, dynamic>> methods,
  String? note,
}) {
  return showDialog<PaymentChoice>(
    context: context,
    builder: (_) => _PaymentDialog(title: title, total: total, paid: paid, methods: methods, note: note),
  );
}

class _PaymentDialog extends StatefulWidget {
  const _PaymentDialog({required this.title, required this.total, required this.paid, required this.methods, this.note});

  final String title;
  final double total;
  final double paid;
  final List<Map<String, dynamic>> methods;
  final String? note;

  @override
  State<_PaymentDialog> createState() => _PaymentDialogState();
}

class _PaymentDialogState extends State<_PaymentDialog> {
  late Map<String, dynamic> method = widget.methods.first;
  late final double due = (widget.total - widget.paid).clamp(0, double.infinity).toDouble();
  late final amount = TextEditingController(text: due.toStringAsFixed(2));
  final tendered = TextEditingController();
  final reference = TextEditingController();
  final tenderedFocus = FocusNode();
  final referenceFocus = FocusNode();
  String? error;

  bool get cash => method['kind'] == 'cash';

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => (cash ? tenderedFocus : referenceFocus).requestFocus());
  }

  double get change {
    final t = double.tryParse(tendered.text) ?? 0;
    final a = double.tryParse(amount.text) ?? 0;
    return t > a ? t - a : 0;
  }

  void submit() {
    final a = double.tryParse(amount.text) ?? 0;
    if (a <= 0) return setState(() => error = 'Enter the amount to pay.');
    if (a > due + 0.004) return setState(() => error = 'That is more than the ${money(due)} due.');
    double? t;
    if (cash && tendered.text.trim().isNotEmpty) {
      t = double.tryParse(tendered.text);
      if (t == null || t + 0.004 < a) return setState(() => error = 'Cash received is less than the amount.');
    }
    if (!cash && method['needs_reference'] == true && reference.text.trim().isEmpty) {
      return setState(() => error = 'Enter the transaction id.');
    }
    Navigator.pop(context, PaymentChoice(method, a, tendered: t, reference: cash ? '' : reference.text.trim()));
  }

  Widget stat(String label, double v, {Color color = ink}) => Expanded(
    child: Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: line),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(label, style: const TextStyle(color: muted, fontSize: 12)),
          const SizedBox(height: 2),
          Text(
            money(v),
            style: TextStyle(fontSize: 20, fontWeight: FontWeight.w800, color: color),
          ),
        ],
      ),
    ),
  );

  @override
  Widget build(BuildContext context) {
    return CallbackShortcuts(
      bindings: {const SingleActivator(LogicalKeyboardKey.f9): submit},
      child: AlertDialog(
        title: Text(widget.title),
        content: SizedBox(
          width: 520,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  stat('Total', widget.total),
                  const SizedBox(width: 8),
                  stat('Paid', widget.paid),
                  const SizedBox(width: 8),
                  stat('Due', due, color: brand),
                ],
              ),
              const SizedBox(height: 16),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final m in widget.methods)
                    ChoiceChip(
                      label: Text('${m['name']}'),
                      selected: m == method,
                      onSelected: (_) {
                        setState(() {
                          method = m;
                          error = null;
                        });
                        WidgetsBinding.instance.addPostFrameCallback(
                          (_) => (cash ? tenderedFocus : referenceFocus).requestFocus(),
                        );
                      },
                    ),
                ],
              ),
              const SizedBox(height: 16),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: amount,
                      keyboardType: const TextInputType.numberWithOptions(decimal: true),
                      decoration: const InputDecoration(labelText: 'Amount to pay'),
                      onChanged: (_) => setState(() {}),
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: cash
                        ? TextField(
                            controller: tendered,
                            focusNode: tenderedFocus,
                            keyboardType: const TextInputType.numberWithOptions(decimal: true),
                            decoration: InputDecoration(labelText: 'Cash received', hintText: amount.text),
                            onChanged: (_) => setState(() {}),
                            onSubmitted: (_) => submit(),
                          )
                        : TextField(
                            controller: reference,
                            focusNode: referenceFocus,
                            decoration: InputDecoration(
                              labelText: method['needs_reference'] == true ? 'Transaction id *' : 'Reference (optional)',
                            ),
                            onSubmitted: (_) => submit(),
                          ),
                  ),
                ],
              ),
              if (cash) ...[
                const SizedBox(height: 12),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(color: brandLight, borderRadius: BorderRadius.circular(10)),
                  child: Text.rich(
                    TextSpan(
                      children: [
                        const TextSpan(text: 'Change to give: '),
                        TextSpan(
                          text: money(change, sign: true),
                          style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 16),
                        ),
                      ],
                    ),
                  ),
                ),
              ],
              const SizedBox(height: 10),
              Text(
                widget.note ?? 'To split the bill, pay part with one method, then the rest with another.',
                style: const TextStyle(color: muted, fontSize: 12.5),
              ),
              if (error != null) ...[const SizedBox(height: 8), Text(error!, style: const TextStyle(color: bad))],
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: good),
            onPressed: submit,
            child: const Row(mainAxisSize: MainAxisSize.min, children: [Text('Take payment'), KeyHint('F9', light: true)]),
          ),
        ],
      ),
    );
  }
}

// ------------------------------------------------------------------ receipt

Future<void> showReceiptDialog(BuildContext context, {required String title, required String text}) {
  return showDialog<void>(
    context: context,
    builder: (c) {
      var printing = false;
      return StatefulBuilder(
        builder: (c, set) {
          Future<void> doPrint() async {
            set(() => printing = true);
            try {
              await printText(text);
              if (c.mounted) {
                Navigator.pop(c);
                toast(context, 'Sent to the printer.', success: true);
              }
            } catch (e) {
              if (c.mounted) toast(c, 'Could not print: $e', error: true);
            } finally {
              if (c.mounted) set(() => printing = false);
            }
          }

          return CallbackShortcuts(
            bindings: {const SingleActivator(LogicalKeyboardKey.f10): doPrint},
            child: AlertDialog(
              title: Text(title),
              content: Container(
                width: 430,
                constraints: const BoxConstraints(maxHeight: 520),
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFFFAFAFA),
                  border: Border.all(color: line),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: SingleChildScrollView(
                  child: SelectableText(text, style: const TextStyle(fontFamily: 'Consolas', fontSize: 12.5, height: 1.3)),
                ),
              ),
              actions: [
                TextButton(onPressed: () => Navigator.pop(c), child: const Text('Close')),
                FilledButton.icon(
                  onPressed: printing ? null : doPrint,
                  icon: const Icon(Icons.print_outlined, size: 18),
                  label: const Row(mainAxisSize: MainAxisSize.min, children: [Text('Print'), KeyHint('F10', light: true)]),
                ),
              ],
            ),
          );
        },
      );
    },
  );
}

// ------------------------------------------------------------------ simple forms

class FieldSpec {
  const FieldSpec(this.name, this.label, {this.number = false, this.lines = 1, this.required = false, this.hint});

  final String name;
  final String label;
  final bool number;
  final int lines;
  final bool required;
  final String? hint;
}

/// A small form in a dialog. Returns the values, or null when cancelled.
Future<Map<String, String>?> showFormDialog(
  BuildContext context, {
  required String title,
  required List<FieldSpec> fields,
  Map<String, Object?> values = const {},
  String submit = 'Save',
  String? intro,
  Widget? extra,
}) {
  final ctrls = {for (final f in fields) f.name: TextEditingController(text: '${values[f.name] ?? ''}')};
  return showDialog<Map<String, String>>(
    context: context,
    builder: (c) {
      String? error;
      return StatefulBuilder(
        builder: (c, set) {
          void done() {
            for (final f in fields) {
              final v = ctrls[f.name]!.text.trim();
              if (f.required && v.isEmpty) return set(() => error = '${f.label} is needed.');
              if (f.number && v.isNotEmpty && double.tryParse(v) == null) return set(() => error = '${f.label}: enter a number.');
            }
            Navigator.pop(c, {for (final e in ctrls.entries) e.key: e.value.text.trim()});
          }

          return AlertDialog(
            title: Text(title),
            content: SizedBox(
              width: 440,
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (intro != null) ...[Text(intro, style: const TextStyle(color: muted)), const SizedBox(height: 14)],
                  for (final (i, f) in fields.indexed) ...[
                    TextField(
                      controller: ctrls[f.name],
                      autofocus: i == 0,
                      maxLines: f.lines,
                      keyboardType: f.number ? const TextInputType.numberWithOptions(decimal: true) : null,
                      decoration: InputDecoration(labelText: f.required ? '${f.label} *' : f.label, hintText: f.hint),
                      onSubmitted: f.lines == 1 ? (_) => done() : null,
                    ),
                    const SizedBox(height: 12),
                  ],
                  ?extra,
                  if (error != null) Text(error!, style: const TextStyle(color: bad)),
                ],
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(c), child: const Text('Cancel')),
              FilledButton(onPressed: done, child: Text(submit)),
            ],
          );
        },
      );
    },
  );
}

Future<bool> confirm(BuildContext context, String title, String message, {String yes = 'Yes', bool danger = false}) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(title),
      content: SizedBox(width: 420, child: Text(message)),
      actions: [
        TextButton(onPressed: () => Navigator.pop(c, false), child: const Text('Cancel')),
        FilledButton(
          style: danger ? FilledButton.styleFrom(backgroundColor: bad) : null,
          onPressed: () => Navigator.pop(c, true),
          child: Text(yes),
        ),
      ],
    ),
  );
  return ok ?? false;
}
