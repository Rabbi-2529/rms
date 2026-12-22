import 'dart:async';
import 'dart:io';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

import 'tickets.dart';

const _columns = [('new', 'New', brand), ('preparing', 'Preparing', warn), ('ready', 'Ready', good)];

/// Seconds a move waits before it goes to the server (the server only lets tickets move forward).
const undoSeconds = 3;

class KitchenScreen extends StatefulWidget {
  const KitchenScreen({super.key, required this.api, required this.onSignedOut});

  final Api api;
  final VoidCallback onSignedOut;

  @override
  State<KitchenScreen> createState() => _KitchenScreenState();
}

class _KitchenScreenState extends State<KitchenScreen> {
  Api get api => widget.api;
  String get role => '${api.store.user?['role'] ?? ''}';

  List<Map<String, dynamic>> kots = [];
  bool loading = true;
  String? error;
  bool live = false;
  bool showTotals = false;
  DateTime now = DateTime.now();

  late String station = '${api.store.cached('kitchen')?['station'] ?? ''}';
  late bool sound = api.store.cached('kitchen')?['sound'] != false;

  final Map<int, DateTime> fresh = {}; // new tickets glow for a while
  final Map<int, (String, Timer)> moving = {}; // ticket → (next status, timer) during the undo time
  final Set<int> sending = {};
  Live? socket;
  Timer? clock;
  Timer? poll;

  @override
  void initState() {
    super.initState();
    load();
    final branch = api.store.branchId;
    if (branch != null) {
      socket = Live(
        api,
        branch,
        onEvent: onEvent,
        onState: (on) {
          if (!mounted) return;
          final was = live;
          setState(() => live = on);
          if (on && !was) load(); // catch up on anything missed while disconnected
        },
      )..start();
    }
    clock = Timer.periodic(const Duration(seconds: 15), (_) {
      if (!mounted) return;
      setState(() {
        now = DateTime.now();
        fresh.removeWhere((_, t) => now.difference(t).inSeconds > 45);
      });
    });
    // a safety net: the live connection carries the changes, this catches anything it missed
    poll = Timer.periodic(const Duration(seconds: 60), (_) => load(quiet: true));
  }

  @override
  void dispose() {
    socket?.stop();
    clock?.cancel();
    poll?.cancel();
    for (final m in moving.values) {
      m.$2.cancel();
    }
    super.dispose();
  }

  Future<void> savePrefs() async {
    api.store.keep('kitchen', {'station': station, 'sound': sound});
    await api.store.save();
  }

  Future<void> load({bool quiet = false}) async {
    try {
      final list = await api.all('/kots/', query: {'status__in': activeStatuses.join(',')});
      if (!mounted) return;
      setState(() {
        kots = list;
        error = null;
        loading = false;
        now = DateTime.now();
      });
    } on ApiError catch (e) {
      if (!mounted) return;
      setState(() {
        loading = false;
        if (!quiet || kots.isEmpty) error = e.offline ? 'No connection to the server. Trying again…' : e.message;
      });
    }
  }

  void onEvent(Map<String, dynamic> msg) {
    if (!mounted) return;
    final data = msg['data'];
    if (data is! Map) return;
    final kot = Map<String, dynamic>.from(data);
    switch (msg['event']) {
      case 'kot.created':
        setState(() {
          kots = upsert(kots, kot);
          fresh[kot['id'] as int] = DateTime.now();
        });
        if (station.isEmpty || kot['station'] == station) {
          ring();
          toast(context, 'New ticket ${kot['number']} · ${ticketTitle(kot)}');
        }
      case 'kot.updated':
        if (moving.containsKey(kot['id'])) return; // our own move is on its way
        setState(() => kots = upsert(kots, kot));
    }
  }

  Future<void> ring() async {
    if (!sound) return;
    if (Platform.isAndroid) {
      // Flutter's alert sound plays only on desktops; the app's Android side plays a beep instead
      try {
        await const MethodChannel('thingbd/sound').invokeMethod<bool>('beep');
      } on PlatformException {
        // no sound available: the ticket still shows with its glow
      }
      return;
    }
    for (var i = 0; i < 2; i++) {
      await SystemSound.play(SystemSoundType.alert);
      await Future<void>.delayed(const Duration(milliseconds: 350));
    }
  }

  // ------------------------------------------------------------------ moving tickets

  void startMove(Map<String, dynamic> kot) {
    final step = nextStep['${kot['status']}'];
    if (step == null) return;
    final id = kot['id'] as int;
    moving[id]?.$2.cancel();
    setState(() => moving[id] = (step.$1, Timer(const Duration(seconds: undoSeconds), () => sendMove(kot, step.$1))));
  }

  void undoMove(int id) {
    moving.remove(id)?.$2.cancel();
    setState(() {});
  }

  Future<void> sendMove(Map<String, dynamic> kot, String status) async {
    final id = kot['id'] as int;
    setState(() => sending.add(id));
    try {
      final updated = Map<String, dynamic>.from(await api.post('/kots/$id/status/', {'status': status}) as Map);
      if (!mounted) return;
      setState(() => kots = upsert(kots, updated));
    } on ApiError catch (e) {
      if (mounted) {
        toast(context, e.offline ? 'No connection: ${kot['number']} was not moved. Try again.' : e.message, error: true);
      }
      unawaited(load(quiet: true));
    } finally {
      moving.remove(id);
      sending.remove(id);
      if (mounted) setState(() {});
    }
  }

  Future<void> printTicket(Map<String, dynamic> kot) async {
    try {
      final r = await api.post('/kots/${kot['id']}/print/') as Map;
      await printText('${r['text']}', title: 'kot');
      if (mounted) toast(context, 'Ticket ${kot['number']} sent to the printer.', success: true);
    } on ApiError catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } catch (e) {
      if (mounted) toast(context, 'Could not print: $e', error: true);
    }
  }

  Future<void> signOut() async {
    socket?.stop();
    await api.signOut();
    widget.onSignedOut();
  }

  // ------------------------------------------------------------------ build

  List<String> get stations {
    final s = kots.map((k) => '${k['station']}').where((x) => x.isNotEmpty).toSet();
    if (station.isNotEmpty) s.add(station);
    return s.toList()..sort();
  }

  @override
  Widget build(BuildContext context) {
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.f5): load,
        const SingleActivator(LogicalKeyboardKey.keyT): () => setState(() => showTotals = !showTotals),
      },
      child: Focus(
        autofocus: true,
        child: Scaffold(
          body: SafeArea(
            child: Column(
              children: [
                _topBar(),
                if (error != null)
                  Container(
                    width: double.infinity,
                    color: const Color(0xFFFEF2F2),
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                    child: Text(
                      error!,
                      style: const TextStyle(color: bad, fontWeight: FontWeight.w600),
                    ),
                  ),
                Expanded(
                  child: loading
                      ? const Center(child: CircularProgressIndicator())
                      : LayoutBuilder(builder: (context, c) => c.maxWidth >= 760 ? _wide() : _narrow()),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _topBar() {
    final h = now.hour.toString().padLeft(2, '0'), m = now.minute.toString().padLeft(2, '0');
    final wide = MediaQuery.sizeOf(context).width >= 760;
    return Container(
      padding: const EdgeInsets.fromLTRB(16, 10, 10, 10),
      child: Row(
        children: [
          Container(
            width: 36,
            height: 36,
            decoration: BoxDecoration(color: brand, borderRadius: BorderRadius.circular(10)),
            alignment: Alignment.center,
            child: const Icon(Icons.soup_kitchen_outlined, color: Colors.white, size: 21),
          ),
          const SizedBox(width: 10),
          const Text(
            'Kitchen',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 20, color: ink),
          ),
          const SizedBox(width: 12),
          if (wide) Pill(api.store.branchName.isEmpty ? 'Branch' : api.store.branchName, color: brand),
          const SizedBox(width: 8),
          Tooltip(
            message: live ? 'New tickets arrive by themselves' : 'Reconnecting… the list still refreshes every minute',
            child: Pill(live ? 'Live' : 'Reconnecting', color: live ? good : warn),
          ),
          const SizedBox(width: 16),
          Expanded(
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: Row(
                children: [
                  _stationChip('', 'All stations'),
                  for (final s in stations) _stationChip(s, s[0].toUpperCase() + s.substring(1)),
                ],
              ),
            ),
          ),
          Text(
            '$h:$m',
            style: const TextStyle(fontSize: 20, fontWeight: FontWeight.w700, color: ink),
          ),
          const SizedBox(width: 6),
          IconButton(
            tooltip: showTotals ? 'Hide dish totals (T)' : 'Dish totals (T)',
            isSelected: showTotals,
            onPressed: () => setState(() => showTotals = !showTotals),
            icon: const Icon(Icons.format_list_numbered),
          ),
          IconButton(
            tooltip: sound ? 'Sound on' : 'Sound off',
            onPressed: () {
              setState(() => sound = !sound);
              savePrefs();
              if (sound) ring();
            },
            icon: Icon(sound ? Icons.volume_up_outlined : Icons.volume_off_outlined, color: sound ? ink : muted),
          ),
          IconButton(tooltip: 'Refresh (F5)', onPressed: load, icon: const Icon(Icons.refresh)),
          PopupMenuButton<String>(
            tooltip: 'Account',
            icon: const Icon(Icons.account_circle_outlined),
            onSelected: (v) => v == 'out' ? signOut() : null,
            itemBuilder: (_) => [
              PopupMenuItem(
                enabled: false,
                child: Text(
                  '${api.store.user?['first_name'] ?? ''} ${api.store.user?['last_name'] ?? ''}'.trim().isEmpty
                      ? '${api.store.user?['username']}'
                      : '${api.store.user?['first_name']} ${api.store.user?['last_name']}',
                ),
              ),
              const PopupMenuItem(value: 'out', child: Text('Sign out')),
            ],
          ),
        ],
      ),
    );
  }

  Widget _stationChip(String value, String label) {
    final on = station == value;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ChoiceChip(
        label: Text(label),
        selected: on,
        showCheckmark: false,
        selectedColor: brand,
        labelStyle: TextStyle(color: on ? Colors.white : ink, fontWeight: FontWeight.w600),
        onSelected: (_) {
          setState(() => station = value);
          savePrefs();
        },
      ),
    );
  }

  Widget _wide() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final (i, c) in _columns.indexed) ...[
            if (i > 0) const SizedBox(width: 12),
            Expanded(child: _column(c.$1, c.$2, c.$3)),
          ],
          if (showTotals) ...[const SizedBox(width: 12), SizedBox(width: 240, child: _totals())],
        ],
      ),
    );
  }

  Widget _narrow() {
    return DefaultTabController(
      length: _columns.length + (showTotals ? 1 : 0),
      child: Column(
        children: [
          TabBar(
            tabs: [
              for (final c in _columns) Tab(text: '${c.$2} (${column(kots, c.$1, station).length})'),
              if (showTotals) const Tab(text: 'Totals'),
            ],
          ),
          Expanded(
            child: TabBarView(
              children: [
                for (final c in _columns)
                  Padding(padding: const EdgeInsets.all(10), child: _column(c.$1, c.$2, c.$3, header: false)),
                if (showTotals) Padding(padding: const EdgeInsets.all(10), child: _totals()),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _column(String status, String label, Color color, {bool header = true}) {
    final list = column(kots, status, station);
    return Container(
      decoration: BoxDecoration(color: const Color(0xFFEEF0F5), borderRadius: BorderRadius.circular(14)),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (header)
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                color: color,
                borderRadius: const BorderRadius.vertical(top: Radius.circular(14)),
              ),
              child: Row(
                children: [
                  Text(
                    label,
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 17),
                  ),
                  const Spacer(),
                  CircleAvatar(
                    radius: 13,
                    backgroundColor: Colors.white,
                    child: Text(
                      '${list.length}',
                      style: TextStyle(color: color, fontWeight: FontWeight.w800, fontSize: 13),
                    ),
                  ),
                ],
              ),
            ),
          Expanded(
            child: list.isEmpty
                ? const Center(
                    child: Text('Nothing here', style: TextStyle(color: muted)),
                  )
                : ListView.separated(
                    padding: const EdgeInsets.all(10),
                    itemCount: list.length,
                    separatorBuilder: (_, _) => const SizedBox(height: 10),
                    itemBuilder: (_, i) => _card(list[i]),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _card(Map<String, dynamic> k) {
    final id = k['id'] as int;
    final age = ageMinutes(k, now);
    final status = '${k['status']}';
    final late = status != 'ready' && age >= 15;
    final slow = status != 'ready' && age >= 10;
    final ageColor = late
        ? bad
        : slow
        ? warn
        : muted;
    final isFresh = fresh.containsKey(id);
    final pending = moving[id];
    final step = nextStep[status];
    final items = ((k['items'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
    return AnimatedContainer(
      duration: const Duration(milliseconds: 300),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(
          color: isFresh
              ? brand
              : late
              ? bad.withValues(alpha: .6)
              : line,
          width: isFresh || late ? 2.5 : 1,
        ),
        boxShadow: isFresh ? [BoxShadow(color: brand.withValues(alpha: .25), blurRadius: 14)] : null,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 12, 12, 4),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    '${ticketTitle(k)}  ·  #${k['order_number']}',
                    style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 17, color: ink),
                  ),
                ),
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                  decoration: BoxDecoration(color: ageColor.withValues(alpha: .12), borderRadius: BorderRadius.circular(99)),
                  child: Text(
                    ageText(age),
                    style: TextStyle(color: ageColor, fontWeight: FontWeight.w800, fontSize: 13),
                  ),
                ),
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 14),
            child: Text(
              '${k['number']} · ${k['station']}${isFresh ? '  ·  NEW' : ''}',
              style: TextStyle(color: isFresh ? brand : muted, fontSize: 12.5, fontWeight: isFresh ? FontWeight.w700 : null),
            ),
          ),
          const SizedBox(height: 6),
          for (final i in items) _itemLine(i),
          const SizedBox(height: 8),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.all(10),
            child: pending != null
                ? Row(
                    children: [
                      Expanded(
                        child: Text(
                          sending.contains(id)
                              ? 'Moving…'
                              : 'Moving to ${pending.$1 == 'preparing'
                                    ? 'Preparing'
                                    : pending.$1 == 'ready'
                                    ? 'Ready'
                                    : 'Served'}…',
                          style: const TextStyle(fontWeight: FontWeight.w700, color: muted),
                        ),
                      ),
                      if (!sending.contains(id))
                        OutlinedButton.icon(
                          onPressed: () => undoMove(id),
                          icon: const Icon(Icons.undo, size: 18),
                          label: const Text('Undo'),
                        ),
                    ],
                  )
                : Row(
                    children: [
                      if (step != null && canMove(role, status))
                        Expanded(
                          child: FilledButton(
                            style: FilledButton.styleFrom(
                              backgroundColor: status == 'new'
                                  ? brand
                                  : status == 'preparing'
                                  ? warn
                                  : good,
                              minimumSize: const Size(0, 50),
                              textStyle: const TextStyle(fontSize: 16, fontWeight: FontWeight.w800),
                            ),
                            onPressed: () => startMove(k),
                            child: Text(step.$2),
                          ),
                        )
                      else
                        const Expanded(
                          child: Text('Waiting for the kitchen', style: TextStyle(color: muted)),
                        ),
                      if (canPrintHere) ...[
                        const SizedBox(width: 8),
                        IconButton.outlined(
                          tooltip: 'Print ticket',
                          onPressed: () => printTicket(k),
                          icon: const Icon(Icons.print_outlined),
                        ),
                      ],
                    ],
                  ),
          ),
        ],
      ),
    );
  }

  Widget _itemLine(Map<String, dynamic> i) {
    final isVoid = i['status'] == 'void';
    final mods = ((i['modifiers'] as List?) ?? const []).map((m) => m is Map ? '${m['name']}' : '$m').toList();
    final notes = '${i['notes'] ?? ''}';
    return Padding(
      padding: const EdgeInsets.fromLTRB(14, 4, 14, 2),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text.rich(
            TextSpan(
              children: [
                TextSpan(
                  text: '${i['quantity']} × ',
                  style: const TextStyle(color: brand),
                ),
                TextSpan(text: '${i['name']}'),
                if (isVoid)
                  const TextSpan(
                    text: '   VOID',
                    style: TextStyle(color: bad, fontSize: 12),
                  ),
              ],
            ),
            style: TextStyle(
              fontSize: 17,
              fontWeight: FontWeight.w700,
              color: isVoid ? muted : ink,
              decoration: isVoid ? TextDecoration.lineThrough : null,
            ),
          ),
          if (mods.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(left: 22),
              child: Text('+ ${mods.join(', ')}', style: const TextStyle(color: muted, fontSize: 14)),
            ),
          if (notes.isNotEmpty)
            Container(
              margin: const EdgeInsets.only(left: 22, top: 3),
              padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
              decoration: BoxDecoration(color: const Color(0xFFFFF7ED), borderRadius: BorderRadius.circular(6)),
              child: Text(
                notes,
                style: const TextStyle(color: Color(0xFFC2410C), fontWeight: FontWeight.w700, fontSize: 14),
              ),
            ),
        ],
      ),
    );
  }

  Widget _totals() {
    final totals = itemTotals(kots, station);
    return Panel(
      padding: const EdgeInsets.all(14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const Text(
            'To cook',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 17, color: ink),
          ),
          Text(
            station.isEmpty ? 'New and preparing, all stations' : 'New and preparing, $station only',
            style: const TextStyle(color: muted, fontSize: 12.5),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: totals.isEmpty
                ? const Text('Nothing to cook.', style: TextStyle(color: muted))
                : ListView(
                    children: [
                      for (final t in totals)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 5),
                          child: Row(
                            children: [
                              SizedBox(
                                width: 38,
                                child: Text(
                                  '${t.$2}',
                                  style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 18, color: brand),
                                ),
                              ),
                              Expanded(
                                child: Text(t.$1, style: const TextStyle(fontSize: 15, fontWeight: FontWeight.w600)),
                              ),
                            ],
                          ),
                        ),
                    ],
                  ),
          ),
        ],
      ),
    );
  }
}
