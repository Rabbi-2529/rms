// Colours, money format and small shared widgets.
import 'package:material_ui/material_ui.dart';

/// The ThingBD logo purple, deepened slightly so white text on buttons reads well (same as the web panel).
const brand = Color(0xFF8357E9);
const brandLight = Color(0xFFF6F2FE);
const ink = Color(0xFF0F172A);
const muted = Color(0xFF64748B);
const line = Color(0xFFE2E8F0);
const page = Color(0xFFF5F6FA);
const good = Color(0xFF16A34A);
const warn = Color(0xFFEA580C);
const bad = Color(0xFFDC2626);

ThemeData appTheme() {
  final scheme = ColorScheme.fromSeed(seedColor: brand, primary: brand, surface: Colors.white);
  return ThemeData(
    colorScheme: scheme,
    scaffoldBackgroundColor: page,
    fontFamily: 'Segoe UI',
    visualDensity: VisualDensity.standard,
    dividerColor: line,
    inputDecorationTheme: InputDecorationTheme(
      isDense: true,
      filled: true,
      fillColor: Colors.white,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
      border: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: line),
      ),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: line),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(10),
        borderSide: const BorderSide(color: brand, width: 2),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(
        minimumSize: const Size(0, 44),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        minimumSize: const Size(0, 44),
        side: const BorderSide(color: line),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(10)),
        textStyle: const TextStyle(fontWeight: FontWeight.w600, fontSize: 14),
      ),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: Colors.white,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
    ),
    snackBarTheme: const SnackBarThemeData(behavior: SnackBarBehavior.floating, width: 460),
  );
}

String currencySign = '';

/// 1234.5 → "1,234.50" (with the restaurant's currency sign when asked).
String money(Object? v, {bool sign = false}) {
  final n = v is num ? v.toDouble() : double.tryParse('${v ?? 0}') ?? 0;
  final neg = n < 0;
  final parts = n.abs().toStringAsFixed(2).split('.');
  final whole = parts[0].replaceAllMapped(RegExp(r'\B(?=(\d{3})+(?!\d))'), (_) => ',');
  final s = '${neg ? '-' : ''}$whole.${parts[1]}';
  return sign && currencySign.isNotEmpty ? '$currencySign $s' : s;
}

double num2(Object? v) => v is num ? v.toDouble() : double.tryParse('${v ?? 0}') ?? 0;

String currencySymbol(String code) =>
    const {'BDT': '৳', 'USD': r'$', 'EUR': '€', 'GBP': '£', 'INR': '₹', 'PKR': 'Rs'}[code] ?? code;

/// A short message at the bottom: green with a tick for [success], red with "!" for [error], dark for a plain note.
void toast(BuildContext context, String message, {bool error = false, bool success = false}) {
  final m = ScaffoldMessenger.maybeOf(context);
  if (m == null) return;
  final color = error
      ? const Color(0xFFD92D20)
      : success
      ? const Color(0xFF079455)
      : ink;
  final icon = error
      ? Icons.error_outline
      : success
      ? Icons.check_circle_outline
      : Icons.info_outline;
  m.hideCurrentSnackBar();
  m.showSnackBar(
    SnackBar(
      content: Row(
        children: [
          Icon(icon, color: Colors.white, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Text(message, style: const TextStyle(fontWeight: FontWeight.w600)),
          ),
        ],
      ),
      backgroundColor: color,
      duration: Duration(seconds: error ? 5 : 3),
    ),
  );
}

/// A small coloured label, e.g. "Preparing".
class Pill extends StatelessWidget {
  const Pill(this.text, {super.key, this.color = muted});

  final String text;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(color: color.withValues(alpha: .12), borderRadius: BorderRadius.circular(99)),
      child: Text(
        text,
        style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w600),
      ),
    );
  }
}

/// White rounded panel.
class Panel extends StatelessWidget {
  const Panel({super.key, required this.child, this.padding = const EdgeInsets.all(12)});

  final Widget child;
  final EdgeInsets padding;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: padding,
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: line),
      ),
      child: child,
    );
  }
}

/// "F9" key hint shown on a button.
class KeyHint extends StatelessWidget {
  const KeyHint(this.label, {super.key, this.light = false});

  final String label;
  final bool light;

  @override
  Widget build(BuildContext context) {
    return Container(
      margin: const EdgeInsets.only(left: 8),
      padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
      decoration: BoxDecoration(
        color: light ? Colors.white.withValues(alpha: .22) : const Color(0xFFF1F5F9),
        borderRadius: BorderRadius.circular(4),
      ),
      child: Text(
        label,
        style: TextStyle(fontSize: 10.5, fontWeight: FontWeight.w700, color: light ? Colors.white : muted),
      ),
    );
  }
}
