// Printing plain text (receipts, kitchen tickets) on this computer's default Windows printer.
import 'dart:io';

bool get canPrintHere => Platform.isWindows;

/// Sends plain text to this computer's default Windows printer.
Future<void> printText(String text, {String title = 'receipt'}) async {
  final file = File(
    '${Directory.systemTemp.path}${Platform.pathSeparator}rms-$title-${DateTime.now().millisecondsSinceEpoch}.txt',
  );
  await file.writeAsString(text);
  try {
    final r = await Process.run(
      'powershell.exe',
      ['-NoProfile', '-NonInteractive', '-Command', r'Get-Content -LiteralPath $env:RMS_PRINT_FILE -Encoding UTF8 | Out-Printer'],
      environment: {'RMS_PRINT_FILE': file.path},
    );
    if (r.exitCode != 0) {
      final msg = '${r.stderr}'.trim();
      throw Exception(msg.isEmpty ? 'The printer did not accept the receipt.' : msg.split('\n').first);
    }
  } finally {
    if (await file.exists()) await file.delete();
  }
}
