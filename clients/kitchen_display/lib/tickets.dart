// Kitchen tickets (KOTs) as the server sends them, and the rules for showing them.

const activeStatuses = ['new', 'preparing', 'ready'];

/// Next step for a ticket: (status sent to the server, button label).
const nextStep = {'new': ('preparing', 'Start'), 'preparing': ('ready', 'Ready'), 'ready': ('served', 'Served')};

/// Roles that cook: they may start tickets and mark them ready (anyone taking orders may mark them served).
const cookRoles = {'owner', 'manager', 'chef'};

bool canMove(String role, String status) => status == 'ready' || cookRoles.contains(role);

/// Minutes since the ticket was sent to the kitchen.
int ageMinutes(Map<String, dynamic> kot, DateTime now) {
  final t = DateTime.tryParse('${kot['created_at']}');
  if (t == null) return 0;
  final m = now.difference(t).inMinutes;
  return m < 0 ? 0 : m;
}

/// "12 min", "1 h 5 min", "2 days".
String ageText(int minutes) {
  if (minutes < 60) return '$minutes min';
  if (minutes < 24 * 60) return minutes % 60 == 0 ? '${minutes ~/ 60} h' : '${minutes ~/ 60} h ${minutes % 60} min';
  final days = minutes ~/ (24 * 60);
  return days == 1 ? '1 day' : '$days days';
}

/// "Table T4", "Takeaway", "Delivery".
String ticketTitle(Map<String, dynamic> kot) {
  final table = '${kot['table_name'] ?? ''}';
  if (table.isNotEmpty) return 'Table $table';
  return const {'takeaway': 'Takeaway', 'delivery': 'Delivery', 'dine_in': 'Dine-in'}[kot['order_type']] ??
      '${kot['order_type'] ?? ''}';
}

/// Adds, replaces or removes a ticket in the list (served and cancelled ones leave the screen).
List<Map<String, dynamic>> upsert(List<Map<String, dynamic>> list, Map<String, dynamic> kot) {
  final out = list.where((k) => k['id'] != kot['id']).toList();
  if (activeStatuses.contains(kot['status'])) out.add(kot);
  return out;
}

/// Tickets of one column, oldest first.
List<Map<String, dynamic>> column(List<Map<String, dynamic>> list, String status, String station) =>
    list.where((k) => k['status'] == status && (station.isEmpty || k['station'] == station)).toList()
      ..sort((a, b) => '${a['created_at']}'.compareTo('${b['created_at']}'));

/// How many of each dish are still to cook (new + preparing), most first: ("Beef Burger", 5).
List<(String, int)> itemTotals(List<Map<String, dynamic>> list, String station) {
  final n = <String, int>{};
  for (final k in list) {
    if (!['new', 'preparing'].contains(k['status'])) continue;
    if (station.isNotEmpty && k['station'] != station) continue;
    for (final i in (k['items'] as List? ?? const [])) {
      final item = i as Map;
      if (item['status'] == 'void') continue;
      n['${item['name']}'] = (n['${item['name']}'] ?? 0) + ((item['quantity'] as num?)?.toInt() ?? 1);
    }
  }
  return n.entries.map((e) => (e.key, e.value)).toList()..sort((a, b) => b.$2.compareTo(a.$2));
}
