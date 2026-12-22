import 'dart:async';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

import '../cart.dart';
import '../outbox.dart';
import '../widgets/dialogs.dart';
import '../widgets/item_dialog.dart';
import 'offline_receipt.dart';

const cashRoles = {'owner', 'manager', 'cashier'};
const modeNames = {'dine_in': 'Dine-in', 'takeaway': 'Takeaway', 'delivery': 'Delivery'};
const modeIcons = {
  'dine_in': Icons.table_restaurant_outlined,
  'takeaway': Icons.shopping_bag_outlined,
  'delivery': Icons.delivery_dining_outlined,
};

class PosScreen extends StatefulWidget {
  const PosScreen({super.key, required this.api, required this.onSignedOut});

  final Api api;
  final VoidCallback onSignedOut;

  @override
  State<PosScreen> createState() => _PosScreenState();
}

class _PosScreenState extends State<PosScreen> {
  Api get api => widget.api;
  late final Outbox outbox = Outbox(api.store, api);
  Map<String, dynamic> get user => api.store.user ?? const {};
  bool get canTakeCash => cashRoles.contains(user['role']);

  bool loading = true;
  bool online = true;
  bool busy = false;
  String? loadError;
  Timer? poll;

  List<Map<String, dynamic>> categories = [];
  List<Map<String, dynamic>> tables = [];
  List<Map<String, dynamic>> openOrders = [];
  List<Map<String, dynamic>> methods = [];
  List<Map<String, dynamic>> counters = [];
  Map<String, dynamic>? settings;
  Map<String, dynamic>? shift;

  String mode = 'dine_in';
  Map<String, dynamic>? table;
  Map<String, dynamic>? order; // the order on the server
  final List<Line> pending = []; // rung up here, not saved yet
  Map<String, dynamic> draft = {}; // customer details before the order exists
  String draftRef = newRef(); // id sent with a new order, so a retry never makes two

  Object category = 'all';
  final search = TextEditingController();
  final searchFocus = FocusNode();
  final keysFocus = FocusNode();

  @override
  void initState() {
    super.initState();
    api.onReachable = (ok) {
      if (ok != online && mounted) {
        setState(() => online = ok);
        if (ok) unawaited(_backOnline());
      }
    };
    load();
    poll = Timer.periodic(const Duration(seconds: 15), (_) => _tick());
  }

  @override
  void dispose() {
    poll?.cancel();
    api.onReachable = null;
    search.dispose();
    searchFocus.dispose();
    keysFocus.dispose();
    super.dispose();
  }

  // ------------------------------------------------------------------ loading

  Future<void> load() async {
    setState(() {
      loading = categories.isEmpty;
      loadError = null;
    });
    try {
      final results = await Future.wait([
        api.get('/menu/pos/'),
        api.all('/tables/', query: {'is_active': 'true'}),
        api.all('/orders/', query: {'status': 'open'}),
        api.get('/pos-settings/'),
        canTakeCash ? api.get('/shifts/current/') : Future.value(null),
        canTakeCash ? api.get('/payment-methods/', query: {'is_active': 'true'}) : Future.value(const []),
        canTakeCash ? api.get('/counters/') : Future.value(const []),
      ]);
      final menu = results[0] as Map;
      categories = _maps(menu['categories']);
      tables = results[1] as List<Map<String, dynamic>>;
      openOrders = results[2] as List<Map<String, dynamic>>;
      settings = Map<String, dynamic>.from(results[3] as Map);
      shift = (results[4] as Map?)?['shift'] == null ? null : Map<String, dynamic>.from((results[4] as Map)['shift'] as Map);
      methods = _maps(results[5]);
      counters = _maps(results[6] is Map ? (results[6] as Map)['results'] : results[6]);
      try {
        final r = await api.get('/restaurant/') as Map;
        currencySign = currencySymbol('${r['currency'] ?? ''}');
      } catch (_) {
        // the sign is only for show
      }
      api.store.keep('pos', {
        'categories': categories,
        'tables': tables,
        'settings': settings,
        'methods': methods,
        'currency': currencySign,
        'saved_at': DateTime.now().toIso8601String(),
      });
      await api.store.save();
      online = true;
      unawaited(_sync());
    } on ApiError catch (e) {
      if (!e.offline) {
        loadError = e.message;
      } else {
        online = false;
        final c = api.store.cached('pos');
        if (c == null) {
          loadError = 'No connection to the server, and no menu saved on this computer yet. Connect once to start.';
        } else {
          categories = _maps(c['categories']);
          tables = _maps(c['tables']);
          settings = (c['settings'] as Map?)?.cast<String, dynamic>();
          methods = _maps(c['methods']);
          currencySign = (c['currency'] as String?) ?? '';
          openOrders = [];
        }
      }
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  static List<Map<String, dynamic>> _maps(Object? v) =>
      ((v as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();

  Future<void> refreshLists() async {
    try {
      final r = await Future.wait([
        api.all('/tables/', query: {'is_active': 'true'}),
        api.all('/orders/', query: {'status': 'open'}),
      ]);
      if (!mounted) return;
      setState(() {
        tables = r[0];
        openOrders = r[1];
      });
    } on ApiError {
      // shown by the online badge; the next tick tries again
    }
  }

  Future<void> reloadOrder({bool force = false}) async {
    final o = order;
    if (o == null) return;
    try {
      final fresh = Map<String, dynamic>.from(await api.get('/orders/${o['id']}/') as Map);
      if (!mounted || order?['id'] != fresh['id'] || (busy && !force)) return;
      setState(() => order = fresh);
    } on ApiError {
      // keep what is shown
    }
  }

  Future<void> _tick() async {
    if (busy || !mounted) return;
    if (!online) {
      try {
        await api.send('GET', '/health/', auth: false);
      } on ApiError {
        return;
      }
      return; // onReachable has switched to online and reloads
    }
    await refreshLists();
    await reloadOrder();
    await _sync();
  }

  Future<void> _backOnline() async {
    toast(context, 'Connection is back.', success: true);
    await load();
  }

  Future<void> _sync() async {
    if (outbox.count == 0) return;
    final n = await outbox.sync();
    if (!mounted) return;
    setState(() {});
    if (n > 0) {
      toast(
        context,
        n == 1 ? 'An order saved offline has been sent to the server.' : '$n orders saved offline have been sent to the server.',
      );
      await refreshLists();
    }
  }

  // ------------------------------------------------------------------ helpers

  /// Runs an action with the buttons locked and errors shown.
  Future<void> run(Future<void> Function() action) async {
    if (busy) return;
    setState(() => busy = true);
    try {
      await action();
    } on ApiError catch (e) {
      if (mounted) toast(context, e.offline ? 'No connection to the server. Try again when it is back.' : e.message, error: true);
    } on StateError catch (e) {
      if (mounted) toast(context, e.message, error: true);
    } finally {
      if (mounted) setState(() => busy = false);
    }
  }

  List<Map<String, dynamic>> get allItems => [for (final c in categories) ..._maps(c['items'])];

  List<Map<String, dynamic>> get visibleItems {
    final q = search.text.trim().toLowerCase();
    if (q.isNotEmpty) {
      return allItems
          .where(
            (i) =>
                '${i['name']}'.toLowerCase().contains(q) ||
                '${i['code'] ?? ''}'.toLowerCase() == q ||
                '${i['code'] ?? ''}'.toLowerCase().startsWith(q),
          )
          .toList();
    }
    if (category == 'all') return allItems;
    return _maps(categories.firstWhere((c) => c['id'] == category, orElse: () => const {})['items']);
  }

  Map<int, int> get countInOrder {
    final n = <int, int>{};
    for (final i in _maps(order?['items'])) {
      if (i['kitchen_status'] != 'void') n[i['menu_item'] as int] = (n[i['menu_item']] ?? 0) + (i['quantity'] as int);
    }
    for (final l in pending) {
      n[l.item['id'] as int] = (n[l.item['id']] ?? 0) + l.quantity;
    }
    return n;
  }

  bool get hasUnsent => pending.isNotEmpty || _maps(order?['items']).any((i) => i['kitchen_status'] == 'pending');

  // ------------------------------------------------------------------ order actions

  Future<void> newOrder({String? toMode, bool ask = true}) async {
    if (ask && pending.isNotEmpty) {
      final ok = await confirm(
        context,
        'Start a new order?',
        'The ${pending.length} unsaved line(s) on this order will be removed.',
        yes: 'Remove them',
        danger: true,
      );
      if (!ok) return;
    }
    setState(() {
      if (toMode != null) mode = toMode;
      table = null;
      order = null;
      pending.clear();
      draft = {};
      draftRef = newRef();
    });
  }

  Future<void> openOrder(int id) async {
    if (pending.isNotEmpty && order?['id'] != id) {
      final ok = await confirm(
        context,
        'Open another order?',
        'The ${pending.length} unsaved line(s) here will be removed.',
        yes: 'Open it',
        danger: true,
      );
      if (!ok) return;
    }
    await run(() async {
      final o = Map<String, dynamic>.from(await api.get('/orders/$id/') as Map);
      setState(() {
        order = o;
        mode = '${o['order_type']}';
        table = tables.where((t) => t['id'] == o['table']).firstOrNull;
        pending.clear();
        draft = {};
      });
    });
  }

  Future<void> tapTable(Map<String, dynamic> t) async {
    final open = _maps(t['open_orders']);
    if (!online) {
      if (open.isNotEmpty) {
        toast(
          context,
          'Table ${t['name']} has an order on the server. It can be opened when the connection is back.',
          error: true,
        );
        return;
      }
    }
    if (open.isEmpty) {
      if (order != null && pending.isEmpty) await newOrder(ask: false);
      if (!mounted) return;
      if (order != null) return toast(context, 'Save or clear this order first.', error: true);
      setState(() {
        mode = 'dine_in';
        table = t;
      });
      return;
    }
    if (open.length == 1) return openOrder(open.first['id'] as int);
    final pick = await showDialog<int>(
      context: context,
      builder: (c) => SimpleDialog(
        title: Text('Table ${t['name']}'),
        children: [
          for (final o in open)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(c, o['id'] as int),
              child: Text('Order #${o['number']}  ·  ${money(o['total'], sign: true)}'),
            ),
          SimpleDialogOption(onPressed: () => Navigator.pop(c, 0), child: const Text('+ New order on this table')),
        ],
      ),
    );
    if (pick == null) return;
    if (pick == 0) {
      await newOrder();
      setState(() {
        mode = 'dine_in';
        table = t;
      });
    } else {
      await openOrder(pick);
    }
  }

  Future<void> addItem(Map<String, dynamic> item) async {
    if (item['available'] == false) return toast(context, '${item['name']} is not available now.', error: true);
    if (order != null && order!['status'] != 'open') return toast(context, 'This order is closed. Start a new one.', error: true);
    Line? l;
    if (_maps(item['variants']).isNotEmpty || _maps(item['modifier_groups']).isNotEmpty) {
      l = await showItemDialog(context, item);
      if (l == null) return;
    } else {
      l = Line(item: item);
    }
    setState(() {
      final same = pending.where((p) => p.sameAs(l!)).firstOrNull;
      if (same != null) {
        same.quantity += l!.quantity;
      } else {
        pending.add(l!);
      }
    });
  }

  Map<String, dynamic> get customerFields => {
    'guests': int.tryParse('${draft['guests'] ?? ''}') ?? 1,
    'customer_name': draft['customer_name'] ?? '',
    'customer_phone': draft['customer_phone'] ?? '',
    'delivery_address': draft['delivery_address'] ?? '',
    'notes': draft['notes'] ?? '',
  };

  void _checkNewOrder() {
    if (mode == 'dine_in' && table == null) throw StateError('Choose a table first (left side), or switch to Takeaway.');
    if (mode == 'delivery' && ('${draft['customer_phone'] ?? ''}'.isEmpty || '${draft['delivery_address'] ?? ''}'.isEmpty)) {
      throw StateError('Delivery orders need the customer\'s phone and address. Press "Customer".');
    }
  }

  /// Saves unsent lines. Creates the order the first time. Returns false when offline with no server order.
  Future<bool> _save({bool kitchen = false}) async {
    if (pending.isEmpty) return true;
    if (order == null) {
      _checkNewOrder();
      try {
        final o = await api.post('/orders/', {
          'client_ref': draftRef,
          'order_type': mode,
          'table': table?['id'],
          'items': pending.map((l) => l.toApi()).toList(),
          'send_to_kitchen': kitchen,
          ...customerFields,
        });
        setState(() {
          order = Map<String, dynamic>.from(o as Map);
          pending.clear();
          draftRef = newRef();
        });
      } on ApiError catch (e) {
        if (e.offline) return false;
        rethrow;
      }
    } else {
      final o = await api.post('/orders/${order!['id']}/add-items/', {'items': pending.map((l) => l.toApi()).toList()});
      setState(() {
        order = Map<String, dynamic>.from(o as Map);
        pending.clear();
      });
      if (kitchen) await _sendKot();
    }
    return true;
  }

  Future<void> _sendKot() async {
    final kots = await api.post('/orders/${order!['id']}/send-kot/') as List;
    if (mounted && kots.isNotEmpty) {
      toast(context, 'Sent to kitchen: ${kots.map((k) => '${k['number']} (${k['station']})').join(', ')}', success: true);
    }
    await reloadOrder(force: true);
  }

  Future<void> saveOrder() => run(() async {
    if (pending.isEmpty) return toast(context, 'Nothing new to save.');
    if (!await _save()) return _saveOffline(kitchen: false);
    if (!mounted) return;
    toast(context, 'Order #${order!['number']} saved.', success: true);
    await refreshLists();
  });

  Future<void> sendKitchen() => run(() async {
    if (!hasUnsent) return toast(context, 'Everything on this order is already with the kitchen.');
    final wasNew = order == null;
    if (!await _save(kitchen: true)) return _saveOffline(kitchen: true);
    if (!mounted) return;
    if (wasNew) {
      toast(context, 'Order #${order!['number']} sent to the kitchen.', success: true);
    } else if (_maps(order!['items']).any((i) => i['kitchen_status'] == 'pending')) {
      await _sendKot();
    }
    await refreshLists();
  });

  /// No connection and no order on the server yet: keep it on this computer and send it later.
  Future<void> _saveOffline({required bool kitchen, PaymentChoice? paid}) async {
    _checkNewOrder();
    final est = Estimate(pending, settings, dineIn: mode == 'dine_in');
    final entry = await outbox.add(
      orderType: mode,
      table: table?['id'] as int?,
      tableName: table?['name'] as String?,
      lines: List.of(pending),
      customer: customerFields,
      sendToKitchen: kitchen || paid != null,
      payment: paid == null ? null : {...paid.toApi(), 'full': paid.amount >= est.total - 0.004},
      total: est.total,
    );
    final lines = List.of(pending);
    final t = table;
    await newOrder(ask: false);
    if (!mounted) return;
    toast(context, 'No connection: saved on this computer as ${entry['label']}. It is sent when the connection is back.');
    if (kitchen || paid != null) {
      await showReceiptDialog(
        context,
        title: paid != null ? 'Receipt ${entry['label']} (offline)' : 'Kitchen ticket ${entry['label']}',
        text: paid != null
            ? offlineReceipt(entry, lines, est, paid, settings, api.store.branchName, t?['name'] as String?)
            : offlineKitchenTicket(entry, lines, t?['name'] as String?),
      );
    }
  }

  Future<bool> _ensureShift() async {
    if (shift != null) return true;
    final ok = await confirm(context, 'Open your shift', 'Payments are recorded in your shift. Open it now?', yes: 'Open shift');
    if (!ok) return false;
    await openShift();
    return shift != null;
  }

  Future<void> pay() async {
    if (!canTakeCash) return toast(context, 'Your role cannot take payments. Ask the cashier.', error: true);
    if (order == null && pending.isEmpty) return toast(context, 'Add items first.');
    if (order != null && order!['status'] != 'open') return toast(context, 'This order is already closed.');
    if (methods.isEmpty) {
      return toast(context, 'No payment methods are set up (Settings → Payment methods on the web panel).', error: true);
    }
    if (online && !await _ensureShift()) return;
    await run(() async {
      if (!await _save()) {
        // offline and the order is not on the server yet: take the money and send it later
        _checkNewOrder();
        final est = Estimate(pending, settings, dineIn: mode == 'dine_in');
        if (!mounted) return;
        final p = await showPaymentDialog(
          context,
          title: 'Payment (offline)',
          total: est.total,
          paid: 0,
          methods: methods,
          note: 'Offline: the server works out the final bill when the connection is back. VAT may differ a little.',
        );
        if (p == null) return;
        await _saveOffline(kitchen: true, paid: p);
        return;
      }
      await refreshLists();
      if (!mounted) return;
      final o = order!;
      final p = await showPaymentDialog(
        context,
        title: 'Payment · order #${o['number']}',
        total: num2(o['total']),
        paid: num2(o['paid_amount']),
        methods: methods,
      );
      if (p == null) return;
      final after = Map<String, dynamic>.from(await api.post('/orders/${o['id']}/pay/', p.toApi()) as Map);
      setState(() => order = after);
      final last = _maps(after['payments']).lastOrNull;
      if (last != null && num2(last['change_amount']) > 0 && mounted) {
        toast(context, 'Give change: ${money(last['change_amount'], sign: true)}');
      }
      if (after['status'] == 'completed') {
        await _showReceipt(after);
        await newOrder(ask: false);
        await refreshLists();
        unawaited(_refreshShift());
      }
    });
  }

  Future<void> _showReceipt(Map<String, dynamic> o) async {
    final r = await api.get('/orders/${o['id']}/receipt/') as Map;
    if (!mounted) return;
    await showReceiptDialog(context, title: 'Receipt · order #${o['number']}', text: '${r['text']}');
  }

  Future<void> receipt() => run(() async {
    if (order == null) return toast(context, 'Open or save an order first.');
    await _showReceipt(order!);
  });

  Future<void> editCustomer() async {
    final src = order ?? draft;
    final v = await showFormDialog(
      context,
      title: 'Customer',
      fields: [
        const FieldSpec('customer_name', 'Name'),
        FieldSpec('customer_phone', 'Phone', required: mode == 'delivery'),
        const FieldSpec('guests', 'Guests', number: true),
        FieldSpec('delivery_address', 'Delivery address', lines: 2, required: mode == 'delivery'),
        const FieldSpec('notes', 'Order note', lines: 2),
      ],
      values: src,
    );
    if (v == null) return;
    final data = {...v, 'guests': int.tryParse(v['guests'] ?? '') ?? 1};
    if (order == null) {
      setState(() => draft = data);
      return;
    }
    await run(() async {
      await api.patch('/orders/${order!['id']}/', data);
      await reloadOrder();
    });
  }

  // ------------------------------------------------------------------ shift

  Future<void> _refreshShift() async {
    try {
      final s = await api.get('/shifts/current/') as Map;
      if (mounted) setState(() => shift = s['shift'] == null ? null : Map<String, dynamic>.from(s['shift'] as Map));
    } on ApiError {
      // shown next time
    }
  }

  Future<void> openShift() async {
    int? counter;
    if (counters.isNotEmpty) {
      counter = await showDialog<int>(
        context: context,
        builder: (c) => SimpleDialog(
          title: const Text('Which cash counter?'),
          children: [
            for (final k in counters)
              SimpleDialogOption(onPressed: () => Navigator.pop(c, k['id'] as int), child: Text('${k['name']}')),
          ],
        ),
      );
      if (counter == null) return;
    }
    if (!mounted) return;
    final v = await showFormDialog(
      context,
      title: 'Open shift',
      intro: 'Count the cash in the drawer before you start.',
      fields: const [FieldSpec('opening_cash', 'Cash in the drawer', number: true, required: true), FieldSpec('notes', 'Note')],
      submit: 'Open shift',
    );
    if (v == null) return;
    await run(() async {
      final s = await api.post('/shifts/open/', {'opening_cash': v['opening_cash'], 'notes': v['notes'], 'counter': counter});
      setState(() => shift = Map<String, dynamic>.from(s as Map));
      if (mounted) toast(context, 'Shift opened.', success: true);
    });
  }

  Future<void> closeShift() async {
    if (shift == null) return;
    final v = await showFormDialog(
      context,
      title: 'Close shift',
      intro: 'Count the cash in the drawer. The difference from what the system expects is recorded.',
      fields: const [FieldSpec('closing_cash', 'Cash counted', number: true, required: true), FieldSpec('notes', 'Note')],
      submit: 'Close shift',
    );
    if (v == null) return;
    await run(() async {
      final s = await api.post('/shifts/${shift!['id']}/close/', {'closing_cash': v['closing_cash'], 'notes': v['notes']}) as Map;
      setState(() => shift = null);
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (c) => AlertDialog(
          title: const Text('Shift closed'),
          content: SizedBox(
            width: 380,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                _sumRow('Opening cash', s['opening_cash']),
                _sumRow('Expected cash', s['expected_cash']),
                _sumRow('Counted', s['closing_cash']),
                const Divider(),
                _sumRow('Difference', s['cash_difference'], strong: true),
              ],
            ),
          ),
          actions: [FilledButton(onPressed: () => Navigator.pop(c), child: const Text('OK'))],
        ),
      );
    });
  }

  Future<void> signOut() async {
    if (pending.isNotEmpty) {
      final ok = await confirm(
        context,
        'Sign out?',
        'The unsaved lines on this order will be removed.',
        yes: 'Sign out',
        danger: true,
      );
      if (!ok) return;
    }
    poll?.cancel();
    await api.signOut();
    widget.onSignedOut();
  }

  // ------------------------------------------------------------------ outbox

  Future<void> showOutbox() async {
    await showDialog<void>(
      context: context,
      builder: (c) => StatefulBuilder(
        builder: (c, set) {
          final list = outbox.entries;
          return AlertDialog(
            title: const Text('Saved offline'),
            content: SizedBox(
              width: 520,
              child: list.isEmpty
                  ? const Text('Nothing is waiting. Every order is on the server.')
                  : Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Text(
                          'These orders were taken without a connection. They are sent automatically when it is back.',
                          style: TextStyle(color: muted),
                        ),
                        const SizedBox(height: 10),
                        for (final e in list)
                          ListTile(
                            contentPadding: EdgeInsets.zero,
                            title: Text(
                              '${e['label']} · ${modeNames[e['order_type']] ?? ''}'
                              '${e['table_name'] != null ? ' · ${e['table_name']}' : ''} · ${money(e['total'], sign: true)}',
                            ),
                            subtitle: Text(
                              e['error'] != null
                                  ? 'Not accepted: ${e['error']}'
                                  : e['branch'] != api.store.branchId
                                  ? 'For another branch'
                                  : e['payment'] != null
                                  ? 'Paid, waiting to send'
                                  : 'Waiting to send',
                              style: TextStyle(color: e['error'] != null ? bad : muted),
                            ),
                            trailing: e['error'] == null
                                ? null
                                : IconButton(
                                    tooltip: 'Remove',
                                    icon: const Icon(Icons.delete_outline),
                                    onPressed: () async {
                                      final ok = await confirm(
                                        c,
                                        'Remove ${e['label']}?',
                                        'It will not reach the server. Enter it again by hand if it is still needed.',
                                        yes: 'Remove',
                                        danger: true,
                                      );
                                      if (ok) {
                                        await outbox.remove(e['ref'] as String);
                                        set(() {});
                                        setState(() {});
                                      }
                                    },
                                  ),
                          ),
                      ],
                    ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(c), child: const Text('Close')),
              if (list.isNotEmpty)
                FilledButton(
                  onPressed: () async {
                    await _sync();
                    set(() {});
                  },
                  child: const Text('Send now'),
                ),
            ],
          );
        },
      ),
    );
  }

  // ------------------------------------------------------------------ build

  @override
  Widget build(BuildContext context) {
    if (loading) return const Scaffold(body: Center(child: CircularProgressIndicator()));
    if (loadError != null) {
      return Scaffold(
        body: Center(
          child: SizedBox(
            width: 440,
            child: Panel(
              padding: const EdgeInsets.all(24),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.cloud_off_outlined, size: 40, color: muted),
                  const SizedBox(height: 12),
                  Text(loadError!, textAlign: TextAlign.center),
                  const SizedBox(height: 18),
                  Row(
                    mainAxisAlignment: MainAxisAlignment.center,
                    children: [
                      OutlinedButton(onPressed: signOut, child: const Text('Sign out')),
                      const SizedBox(width: 10),
                      FilledButton(onPressed: load, child: const Text('Try again')),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    }
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.f2): () => searchFocus.requestFocus(),
        const SingleActivator(LogicalKeyboardKey.f7): saveOrder,
        const SingleActivator(LogicalKeyboardKey.f8): sendKitchen,
        const SingleActivator(LogicalKeyboardKey.f9): pay,
        const SingleActivator(LogicalKeyboardKey.f10): receipt,
        const SingleActivator(LogicalKeyboardKey.f5): () => online ? load() : _tick(),
        const SingleActivator(LogicalKeyboardKey.escape): () => newOrder(),
      },
      child: Focus(
        focusNode: keysFocus,
        autofocus: true,
        child: Scaffold(
          body: Column(
            children: [
              _topBar(),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      SizedBox(width: 270, child: _left()),
                      const SizedBox(width: 12),
                      Expanded(child: _menu()),
                      const SizedBox(width: 12),
                      SizedBox(width: 380, child: _orderPanel()),
                    ],
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _topBar() {
    final name = [user['first_name'], user['last_name']].where((x) => '${x ?? ''}'.isNotEmpty).join(' ');
    return Container(
      height: 60,
      padding: const EdgeInsets.symmetric(horizontal: 16),
      child: Row(
        children: [
          Container(
            width: 34,
            height: 34,
            decoration: BoxDecoration(color: brand, borderRadius: BorderRadius.circular(9)),
            alignment: Alignment.center,
            child: const Text(
              'T',
              style: TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 17),
            ),
          ),
          const SizedBox(width: 10),
          const Text(
            'POS',
            style: TextStyle(fontWeight: FontWeight.w800, fontSize: 18, color: ink),
          ),
          const SizedBox(width: 14),
          Pill(api.store.branchName.isEmpty ? 'Branch' : api.store.branchName, color: brand),
          const SizedBox(width: 8),
          Tooltip(
            message: online ? 'Connected to ${api.store.server}' : 'No connection. New orders are saved on this computer.',
            child: Pill(online ? 'Online' : 'Offline', color: online ? good : bad),
          ),
          if (outbox.count > 0) ...[
            const SizedBox(width: 8),
            ActionChip(
              avatar: Icon(Icons.cloud_upload_outlined, size: 16, color: outbox.failed > 0 ? bad : warn),
              label: Text('${outbox.count} waiting to send'),
              onPressed: showOutbox,
            ),
          ],
          const Spacer(),
          if (canTakeCash) ...[
            if (shift == null)
              OutlinedButton.icon(
                onPressed: online ? openShift : null,
                icon: const Icon(Icons.lock_open_outlined, size: 18),
                label: const Text('Open shift'),
              )
            else ...[
              Text(
                'Shift open${shift!['counter_name'] != null && '${shift!['counter_name']}'.isNotEmpty ? ' · ${shift!['counter_name']}' : ''}',
                style: const TextStyle(color: muted, fontSize: 13),
              ),
              const SizedBox(width: 8),
              OutlinedButton(onPressed: online ? closeShift : null, child: const Text('Close shift')),
            ],
            const SizedBox(width: 14),
          ],
          IconButton(tooltip: 'Refresh (F5)', onPressed: () => online ? load() : _tick(), icon: const Icon(Icons.refresh)),
          const SizedBox(width: 6),
          Column(
            mainAxisAlignment: MainAxisAlignment.center,
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(
                name.isEmpty ? '${user['username']}' : name,
                style: const TextStyle(fontWeight: FontWeight.w700, color: ink),
              ),
              Text('${user['role_display'] ?? user['role'] ?? ''}', style: const TextStyle(color: muted, fontSize: 12)),
            ],
          ),
          const SizedBox(width: 8),
          TextButton(onPressed: signOut, child: const Text('Sign out')),
        ],
      ),
    );
  }

  // left: order type, tables, open orders
  Widget _left() {
    final ofMode = openOrders.where((o) => o['order_type'] == mode).toList();
    final areas = <String, List<Map<String, dynamic>>>{};
    for (final t in tables) {
      areas.putIfAbsent('${t['area_name'] ?? 'Tables'}', () => []).add(t);
    }
    return Panel(
      padding: const EdgeInsets.all(10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              for (final m in modeNames.keys)
                Expanded(
                  child: Padding(padding: const EdgeInsets.all(2), child: _modeButton(m)),
                ),
            ],
          ),
          const SizedBox(height: 10),
          Expanded(
            child: ListView(
              children: [
                if (mode == 'dine_in')
                  for (final e in areas.entries) ...[
                    Padding(
                      padding: const EdgeInsets.fromLTRB(2, 8, 2, 6),
                      child: Text(
                        e.key.toUpperCase(),
                        style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: muted, letterSpacing: .6),
                      ),
                    ),
                    Wrap(spacing: 8, runSpacing: 8, children: [for (final t in e.value) _tableTile(t)]),
                  ]
                else ...[
                  const Padding(
                    padding: EdgeInsets.fromLTRB(2, 4, 2, 8),
                    child: Text(
                      'OPEN ORDERS',
                      style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: muted, letterSpacing: .6),
                    ),
                  ),
                  if (!online)
                    const Text('Open orders show when the connection is back.', style: TextStyle(color: muted, fontSize: 13)),
                  if (online && ofMode.isEmpty) const Text('None right now.', style: TextStyle(color: muted, fontSize: 13)),
                  for (final o in ofMode) _orderRow(o),
                ],
                if (mode == 'dine_in' && tables.isEmpty)
                  const Padding(
                    padding: EdgeInsets.all(8),
                    child: Text('No tables yet. Add them in the web panel.', style: TextStyle(color: muted)),
                  ),
              ],
            ),
          ),
          const Divider(),
          Row(
            children: const [
              _Legend(color: good, text: 'Free'),
              SizedBox(width: 10),
              _Legend(color: warn, text: 'In use'),
              SizedBox(width: 10),
              _Legend(color: brand, text: 'Booked'),
            ],
          ),
        ],
      ),
    );
  }

  Future<void> pickMode(String m) async {
    if (mode == m) return;
    if (order != null || pending.isNotEmpty) {
      await newOrder(toMode: m);
    } else {
      setState(() {
        mode = m;
        table = null;
      });
    }
  }

  Widget _modeButton(String m) {
    final on = mode == m;
    return Semantics(
      button: true,
      selected: on,
      label: modeNames[m],
      onTap: () => pickMode(m),
      excludeSemantics: true,
      child: Material(
        color: on ? brandLight : Colors.transparent,
        borderRadius: BorderRadius.circular(10),
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: () => pickMode(m),
          child: Container(
            padding: const EdgeInsets.symmetric(vertical: 8),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(10),
              border: Border.all(color: on ? brand : line),
            ),
            child: Column(
              children: [
                Icon(modeIcons[m], size: 20, color: on ? brand : muted),
                const SizedBox(height: 2),
                Text(
                  modeNames[m]!,
                  style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600, color: on ? brand : ink),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }

  Widget _tableTile(Map<String, dynamic> t) {
    final open = _maps(t['open_orders']);
    final status = '${t['status']}';
    final color = status == 'occupied' || open.isNotEmpty
        ? warn
        : status == 'reserved'
        ? brand
        : good;
    final selected = table?['id'] == t['id'];
    final total = open.fold<double>(0, (s, o) => s + num2(o['total']));
    return Semantics(
      button: true,
      label: 'Table ${t['name']}${open.isEmpty ? '' : ', in use'}',
      onTap: () => tapTable(t),
      excludeSemantics: true,
      child: InkWell(
        onTap: () => tapTable(t),
        borderRadius: BorderRadius.circular(12),
        child: Container(
          width: 74,
          height: 70,
          padding: const EdgeInsets.all(6),
          decoration: BoxDecoration(
            color: open.isNotEmpty ? const Color(0xFFFFF7ED) : Colors.white,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: selected ? brand : color.withValues(alpha: .45), width: selected ? 2.5 : 1.2),
          ),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Text(
                '${t['name']}',
                style: TextStyle(fontWeight: FontWeight.w800, fontSize: 15, color: color == good ? ink : color),
              ),
              const SizedBox(height: 2),
              Text(
                open.isEmpty ? '${t['capacity'] ?? ''} seats' : money(total),
                style: const TextStyle(fontSize: 11, color: muted),
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ),
    );
  }

  Widget _orderRow(Map<String, dynamic> o) {
    final on = order?['id'] == o['id'];
    final who = '${o['customer_name'] ?? ''}'.isNotEmpty ? '${o['customer_name']}' : '${o['source'] ?? ''}'.toUpperCase();
    return Padding(
      padding: const EdgeInsets.only(bottom: 6),
      child: Semantics(
        button: true,
        label: 'Order ${o['number']}, $who, ${money(o['total'])}',
        onTap: () => openOrder(o['id'] as int),
        excludeSemantics: true,
        child: Material(
          color: on ? brandLight : Colors.white,
          borderRadius: BorderRadius.circular(10),
          child: InkWell(
            borderRadius: BorderRadius.circular(10),
            onTap: () => openOrder(o['id'] as int),
            child: Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(10),
                border: Border.all(color: on ? brand : line),
              ),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('#${o['number']}', style: const TextStyle(fontWeight: FontWeight.w700)),
                        Text(
                          who,
                          style: const TextStyle(color: muted, fontSize: 12),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ),
                  ),
                  Text(money(o['total']), style: const TextStyle(fontWeight: FontWeight.w700)),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  // middle: search, categories, item tiles
  Widget _menu() {
    final items = visibleItems;
    final counts = countInOrder;
    return Panel(
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          TextField(
            controller: search,
            focusNode: searchFocus,
            decoration: InputDecoration(
              prefixIcon: const Icon(Icons.search, size: 20),
              hintText: 'Search menu or code…',
              suffixIcon: search.text.isEmpty
                  ? const Padding(padding: EdgeInsets.all(12), child: KeyHint('F2'))
                  : IconButton(icon: const Icon(Icons.close, size: 18), onPressed: () => setState(search.clear)),
            ),
            onChanged: (_) => setState(() {}),
            onSubmitted: (_) {
              // Enter adds the first match: type a code, press Enter, next
              final list = visibleItems;
              if (list.isNotEmpty) {
                addItem(list.first);
                setState(search.clear);
                searchFocus.requestFocus();
              }
            },
          ),
          const SizedBox(height: 10),
          SizedBox(
            height: 36,
            child: ListView(
              scrollDirection: Axis.horizontal,
              children: [
                _catChip('all', 'Show all', allItems.length),
                for (final c in categories) _catChip(c['id'] as Object, '${c['name']}', _maps(c['items']).length),
              ],
            ),
          ),
          const SizedBox(height: 10),
          Expanded(
            child: items.isEmpty
                ? const Center(
                    child: Text('No items match.', style: TextStyle(color: muted)),
                  )
                : GridView.builder(
                    gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
                      maxCrossAxisExtent: 180,
                      mainAxisExtent: 172,
                      crossAxisSpacing: 10,
                      mainAxisSpacing: 10,
                    ),
                    itemCount: items.length,
                    itemBuilder: (_, i) => _itemTile(items[i], counts[items[i]['id']] ?? 0),
                  ),
          ),
        ],
      ),
    );
  }

  Widget _catChip(Object id, String label, int n) {
    final on = search.text.isEmpty && category == id;
    return Padding(
      padding: const EdgeInsets.only(right: 8),
      child: ChoiceChip(
        label: Text('$label  $n'),
        selected: on,
        showCheckmark: false,
        selectedColor: brand,
        labelStyle: TextStyle(color: on ? Colors.white : ink, fontWeight: FontWeight.w600),
        onSelected: (_) => setState(() {
          category = id;
          search.clear();
        }),
      ),
    );
  }

  Widget _itemTile(Map<String, dynamic> item, int inOrder) {
    final variants = _maps(item['variants']);
    final available = item['available'] != false;
    final price = variants.isEmpty
        ? money(item['price'])
        : '${money(variants.map((v) => num2(v['price'])).reduce((a, b) => a < b ? a : b))} – '
              '${money(variants.map((v) => num2(v['price'])).reduce((a, b) => a > b ? a : b))}';
    final image = item['image'] as String?;
    final hue = ((item['id'] as int) * 47) % 360;
    final initials = '${item['name']}'.split(' ').where((w) => w.isNotEmpty).take(2).map((w) => w[0].toUpperCase()).join();
    final placeholder = Container(
      color: HSLColor.fromAHSL(1, hue.toDouble(), .7, .93).toColor(),
      alignment: Alignment.center,
      child: Text(
        initials,
        style: TextStyle(
          fontSize: 22,
          fontWeight: FontWeight.w800,
          color: HSLColor.fromAHSL(1, hue.toDouble(), .5, .4).toColor(),
        ),
      ),
    );
    return Semantics(
      button: true,
      label: '${item['name']}, $price${available ? '' : ', not available'}',
      onTap: () => addItem(item),
      excludeSemantics: true,
      child: Opacity(
        opacity: available ? 1 : .5,
        child: Material(
          color: Colors.white,
          borderRadius: BorderRadius.circular(14),
          clipBehavior: Clip.antiAlias,
          child: InkWell(
            onTap: () => addItem(item),
            child: Container(
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: inOrder > 0 ? brand : line),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Expanded(
                    child: Stack(
                      fit: StackFit.expand,
                      children: [
                        image == null || image.isEmpty
                            ? placeholder
                            : Image.network(image, fit: BoxFit.cover, errorBuilder: (_, _, _) => placeholder),
                        if (inOrder > 0)
                          Positioned(
                            top: 6,
                            right: 6,
                            child: CircleAvatar(
                              radius: 12,
                              backgroundColor: brand,
                              child: Text(
                                '$inOrder',
                                style: const TextStyle(color: Colors.white, fontSize: 12, fontWeight: FontWeight.w800),
                              ),
                            ),
                          ),
                        if (!available) const Positioned(left: 6, top: 6, child: Pill('Not available', color: bad)),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.fromLTRB(10, 8, 10, 10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          '${item['name']}',
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(fontWeight: FontWeight.w700, color: ink),
                        ),
                        const SizedBox(height: 2),
                        Row(
                          children: [
                            Expanded(
                              child: Text(
                                price,
                                style: const TextStyle(color: brand, fontWeight: FontWeight.w700, fontSize: 13),
                              ),
                            ),
                            if ('${item['code'] ?? ''}'.isNotEmpty)
                              Text('${item['code']}', style: const TextStyle(color: muted, fontSize: 11)),
                          ],
                        ),
                      ],
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  // right: the order
  Widget _orderPanel() {
    final o = order;
    final items = _maps(o?['items']);
    final est = Estimate(pending, settings, dineIn: mode == 'dine_in');
    final who = '${(o ?? draft)['customer_name'] ?? ''}';
    final title = o == null ? 'New order' : 'Order #${o['number']}';
    final sub = [
      modeNames[mode],
      if (table != null) 'Table ${table!['name']}',
      if (who.isNotEmpty) who,
      if (o != null && o['status'] != 'open') '${o['status']}'.toUpperCase(),
    ].join(' · ');
    return Panel(
      padding: EdgeInsets.zero,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Container(
            padding: const EdgeInsets.fromLTRB(16, 14, 10, 14),
            decoration: const BoxDecoration(
              color: ink,
              borderRadius: BorderRadius.vertical(top: Radius.circular(13)),
            ),
            child: Row(
              children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 17),
                      ),
                      const SizedBox(height: 2),
                      Text(
                        mode == 'dine_in' && table == null && o == null ? 'Choose a table' : sub,
                        style: const TextStyle(color: Color(0xFFCBD5E1), fontSize: 12.5),
                      ),
                    ],
                  ),
                ),
                IconButton(
                  tooltip: 'Customer',
                  onPressed: editCustomer,
                  icon: const Icon(Icons.person_outline, color: Colors.white),
                ),
                IconButton(
                  tooltip: 'New order (Esc)',
                  onPressed: () => newOrder(),
                  icon: const Icon(Icons.add_circle_outline, color: Colors.white),
                ),
              ],
            ),
          ),
          Expanded(
            child: items.isEmpty && pending.isEmpty
                ? const Center(
                    child: Padding(
                      padding: EdgeInsets.all(24),
                      child: Text(
                        'Tap menu items to add them.\nType a code and press Enter for speed.',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: muted),
                      ),
                    ),
                  )
                : ListView(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    children: [
                      for (final i in items) _serverLine(i),
                      if (pending.isNotEmpty) ...[
                        Padding(
                          padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
                          child: Text(
                            o == null ? 'NOT SAVED YET' : 'NEW (NOT SAVED YET)',
                            style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w700, color: warn, letterSpacing: .6),
                          ),
                        ),
                        for (final l in pending) _pendingLine(l),
                      ],
                    ],
                  ),
          ),
          const Divider(height: 1),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 6),
            child: Column(
              children: [
                if (o != null) ...[
                  _sumRow('Subtotal', o['subtotal']),
                  if (_discounts(o) > 0) _sumRow('Discounts', -_discounts(o)),
                  if (num2(o['service_charge_amount']) > 0) _sumRow('Service charge', o['service_charge_amount']),
                  if (num2(o['tax_amount']) > 0) _sumRow('VAT', o['tax_amount']),
                  if (num2(o['delivery_fee']) > 0) _sumRow('Delivery', o['delivery_fee']),
                  if (num2(o['paid_amount']) > 0) _sumRow('Paid', o['paid_amount']),
                  if (pending.isNotEmpty) _sumRow('New items (about)', est.total),
                  _sumRow(
                    num2(o['paid_amount']) > 0 ? 'Due' : 'Total',
                    num2(o['due_amount']) + (pending.isEmpty ? 0 : est.total),
                    strong: true,
                  ),
                ] else ...[
                  _sumRow('Subtotal', est.subtotal),
                  if (est.service > 0) _sumRow('Service charge', est.service),
                  if (est.tax > 0) _sumRow('VAT', est.tax),
                  _sumRow('Total', est.total, strong: true),
                ],
              ],
            ),
          ),
          Padding(
            padding: const EdgeInsets.fromLTRB(12, 4, 12, 12),
            child: Column(
              children: [
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        onPressed: busy || pending.isEmpty ? null : saveOrder,
                        child: const Row(mainAxisAlignment: MainAxisAlignment.center, children: [Text('Save'), KeyHint('F7')]),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      flex: 2,
                      child: FilledButton(
                        style: FilledButton.styleFrom(backgroundColor: const Color(0xFF7C3AED)),
                        onPressed: busy || !hasUnsent ? null : sendKitchen,
                        child: const Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [Text('Send to kitchen'), KeyHint('F8', light: true)],
                        ),
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        onPressed: busy || o == null ? null : receipt,
                        child: const Row(mainAxisAlignment: MainAxisAlignment.center, children: [Text('Bill'), KeyHint('F10')]),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      flex: 2,
                      child: FilledButton(
                        style: FilledButton.styleFrom(backgroundColor: good, minimumSize: const Size(0, 52)),
                        onPressed: busy || !canTakeCash || (o == null && pending.isEmpty) || (o != null && o['status'] != 'open')
                            ? null
                            : pay,
                        child: Row(
                          mainAxisAlignment: MainAxisAlignment.center,
                          children: [
                            Text(
                              'Pay  ${money(o == null ? est.total : num2(o['due_amount']) + (pending.isEmpty ? 0 : est.total), sign: true)}',
                              style: const TextStyle(fontSize: 16),
                            ),
                            const KeyHint('F9', light: true),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  double _discounts(Map<String, dynamic> o) =>
      num2(o['discount_amount']) +
      num2(o['coupon_discount']) +
      num2(o['points_discount']) +
      num2(o['offer_discount']) +
      num2(o['delivery_discount']);

  static const _statusText = {
    'pending': ('Not sent', warn),
    'new': ('Sent', muted),
    'preparing': ('Preparing', Color(0xFF2563EB)),
    'ready': ('Ready', good),
    'served': ('Served', muted),
    'void': ('Void', bad),
  };

  Widget _serverLine(Map<String, dynamic> i) {
    final st = _statusText['${i['kitchen_status']}'] ?? ('${i['kitchen_status']}', muted);
    final void_ = i['kitchen_status'] == 'void';
    final mods = _maps(i['modifiers']).map((m) => '+ ${m['name']}').join('  ');
    final extra = [mods, if ('${i['notes'] ?? ''}'.isNotEmpty) '“${i['notes']}”'].where((s) => s.isNotEmpty).join('  ');
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(
            width: 28,
            child: Text(
              '${i['quantity']}×',
              style: const TextStyle(fontWeight: FontWeight.w700, color: muted),
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '${i['name']}${'${i['variant_name'] ?? ''}'.isNotEmpty ? ' (${i['variant_name']})' : ''}',
                  style: TextStyle(fontWeight: FontWeight.w600, decoration: void_ ? TextDecoration.lineThrough : null),
                ),
                if (extra.isNotEmpty) Text(extra, style: const TextStyle(color: muted, fontSize: 12)),
                const SizedBox(height: 3),
                Pill(st.$1, color: st.$2),
              ],
            ),
          ),
          Text(
            money(i['line_total']),
            style: TextStyle(fontWeight: FontWeight.w600, color: void_ ? muted : ink),
          ),
        ],
      ),
    );
  }

  Widget _pendingLine(Line l) {
    return Container(
      margin: const EdgeInsets.symmetric(horizontal: 10, vertical: 3),
      padding: const EdgeInsets.fromLTRB(8, 6, 8, 6),
      decoration: BoxDecoration(
        color: const Color(0xFFFFFBF5),
        borderRadius: BorderRadius.circular(10),
        border: Border.all(color: const Color(0xFFFED7AA)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(l.title, style: const TextStyle(fontWeight: FontWeight.w600)),
                if (l.detail.isNotEmpty) Text(l.detail, style: const TextStyle(color: muted, fontSize: 12)),
                Text(money(l.total), style: const TextStyle(color: muted, fontSize: 12.5)),
              ],
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            onPressed: () => setState(() => l.quantity > 1 ? l.quantity-- : pending.remove(l)),
            icon: Icon(l.quantity > 1 ? Icons.remove : Icons.delete_outline, size: 18),
          ),
          SizedBox(
            width: 22,
            child: Text(
              '${l.quantity}',
              textAlign: TextAlign.center,
              style: const TextStyle(fontWeight: FontWeight.w800),
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            onPressed: () => setState(() => l.quantity++),
            icon: const Icon(Icons.add, size: 18),
          ),
        ],
      ),
    );
  }
}

Widget _sumRow(String label, Object? value, {bool strong = false}) {
  return Padding(
    padding: const EdgeInsets.symmetric(vertical: 2),
    child: Row(
      children: [
        Text(
          label,
          style: TextStyle(
            color: strong ? ink : muted,
            fontWeight: strong ? FontWeight.w800 : FontWeight.w400,
            fontSize: strong ? 17 : 13.5,
          ),
        ),
        const Spacer(),
        Text(
          money(value, sign: strong),
          style: TextStyle(color: ink, fontWeight: strong ? FontWeight.w800 : FontWeight.w600, fontSize: strong ? 19 : 13.5),
        ),
      ],
    ),
  );
}

class _Legend extends StatelessWidget {
  const _Legend({required this.color, required this.text});

  final Color color;
  final String text;

  @override
  Widget build(BuildContext context) => Row(
    children: [
      Container(
        width: 8,
        height: 8,
        decoration: BoxDecoration(color: color, shape: BoxShape.circle),
      ),
      const SizedBox(width: 4),
      Text(text, style: const TextStyle(fontSize: 11.5, color: muted)),
    ],
  );
}
