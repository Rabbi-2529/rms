import 'package:material_ui/material_ui.dart';

import 'api.dart';
import 'ui.dart';

/// Sign in with a password or the 4–6 digit POS PIN, then pick the branch if the user has none of their own.
class LoginScreen extends StatefulWidget {
  const LoginScreen({super.key, required this.api, required this.onSignedIn, required this.appName, this.roles});

  final Api api;
  final VoidCallback onSignedIn;

  /// Shown under the platform name, e.g. "POS for Windows".
  final String appName;

  /// Roles allowed to use this app (null: any restaurant role), with the message for the others.
  final (Set<String>, String)? roles;

  @override
  State<LoginScreen> createState() => _LoginScreenState();
}

class _LoginScreenState extends State<LoginScreen> {
  late final _server = TextEditingController(text: widget.api.store.server);
  late final _user = TextEditingController(text: widget.api.store.lastUsername);
  final _secret = TextEditingController();
  bool _pin = false;
  bool _busy = false;
  bool _showServer = false;
  String? _error;
  String _platform = 'ThingBD';

  @override
  void initState() {
    super.initState();
    _loadPlatform();
  }

  Future<void> _loadPlatform() async {
    try {
      final p = await widget.api.send('GET', '/platform/', auth: false) as Map;
      if (mounted && (p['name'] ?? '').toString().isNotEmpty) setState(() => _platform = p['name'] as String);
    } catch (_) {
      // name stays ThingBD; the server address may still need setting
    }
  }

  Future<void> _submit() async {
    final store = widget.api.store;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      final server = _server.text.trim();
      if (!RegExp(r'^https?://').hasMatch(server)) throw ApiError('The server address starts with http:// or https://', 400);
      store.server = server;
      final username = _user.text.trim();
      final data = await widget.api.send(
        'POST',
        _pin ? '/auth/pin-login/' : '/auth/login/',
        body: _pin ? {'username': username, 'pin': _secret.text.trim()} : {'username': username, 'password': _secret.text},
        auth: false,
      ) as Map;
      final user = Map<String, dynamic>.from(data['user'] as Map);
      if (user['is_root'] == true || user['role'] == 'root') {
        throw ApiError('The platform admin cannot use this app. Sign in with a restaurant account.', 403);
      }
      final allowed = widget.roles;
      if (allowed != null && !allowed.$1.contains(user['role'])) throw ApiError(allowed.$2, 403);
      store.signIn(data['access'] as String, data['refresh'] as String, user);
      store.lastUsername = username;
      if (user['branch'] == null) {
        final branches = await widget.api.all('/branches/', query: {'is_active': 'true'});
        if (branches.isEmpty) throw ApiError('This restaurant has no active branch yet.', 400);
        final keep = branches.where((b) => b['id'] == store.branchId).firstOrNull;
        final chosen = keep ?? (branches.length == 1 ? branches.first : await _chooseBranch(branches));
        if (chosen == null) {
          store.signOut();
          throw ApiError('Choose the branch this computer works in.', 400);
        }
        store.setBranch(chosen['id'] as int, chosen['name'] as String);
      }
      await store.save();
      _secret.clear();
      widget.onSignedIn();
    } on ApiError catch (e) {
      setState(
        () => _error = e.offline
            ? 'Cannot reach the server at ${_server.text.trim()}. Check the address and the network.'
            : e.message,
      );
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<Map<String, dynamic>?> _chooseBranch(List<Map<String, dynamic>> branches) {
    return showDialog<Map<String, dynamic>>(
      context: context,
      builder: (c) => SimpleDialog(
        title: const Text('Which branch is this computer in?'),
        children: [
          for (final b in branches)
            SimpleDialogOption(
              onPressed: () => Navigator.pop(c, b),
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 6),
                child: Text('${b['name']}${b['is_main'] == true ? '  (main)' : ''}', style: const TextStyle(fontSize: 15)),
              ),
            ),
        ],
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: Container(
        decoration: const BoxDecoration(
          gradient: RadialGradient(center: Alignment(-.9, -1), radius: 1.6, colors: [Color(0xFFEAE2FE), page]),
        ),
        alignment: Alignment.center,
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(24),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 420),
            child: Panel(
              padding: const EdgeInsets.fromLTRB(28, 28, 28, 22),
              child: AutofillGroup(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Container(
                          width: 42,
                          height: 42,
                          decoration: BoxDecoration(color: brand, borderRadius: BorderRadius.circular(11)),
                          alignment: Alignment.center,
                          child: Text(
                            _platform.isEmpty ? 'T' : _platform[0].toUpperCase(),
                            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w800, fontSize: 20),
                          ),
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                _platform,
                                style: const TextStyle(fontWeight: FontWeight.w800, fontSize: 18, color: ink),
                              ),
                              Text(widget.appName, style: const TextStyle(color: muted, fontSize: 13)),
                            ],
                          ),
                        ),
                        IconButton(
                          tooltip: 'Server address',
                          onPressed: () => setState(() => _showServer = !_showServer),
                          icon: const Icon(Icons.dns_outlined, color: muted),
                        ),
                      ],
                    ),
                    const SizedBox(height: 22),
                    if (_showServer) ...[
                      TextField(
                        controller: _server,
                        decoration: const InputDecoration(labelText: 'Server address', hintText: 'https://rms.example.com'),
                      ),
                      const SizedBox(height: 14),
                    ],
                    SegmentedButton<bool>(
                      segments: const [
                        ButtonSegment(value: false, label: Text('Password'), icon: Icon(Icons.lock_outline, size: 18)),
                        ButtonSegment(value: true, label: Text('POS PIN'), icon: Icon(Icons.pin_outlined, size: 18)),
                      ],
                      selected: {_pin},
                      onSelectionChanged: (s) => setState(() {
                        _pin = s.first;
                        _secret.clear();
                      }),
                    ),
                    const SizedBox(height: 16),
                    TextField(
                      controller: _user,
                      autofocus: _user.text.isEmpty,
                      autofillHints: const [AutofillHints.username],
                      decoration: const InputDecoration(labelText: 'Username'),
                      textInputAction: TextInputAction.next,
                    ),
                    const SizedBox(height: 14),
                    TextField(
                      controller: _secret,
                      autofocus: _user.text.isNotEmpty,
                      obscureText: true,
                      keyboardType: _pin ? TextInputType.number : TextInputType.visiblePassword,
                      maxLength: _pin ? 6 : null,
                      autofillHints: _pin ? null : const [AutofillHints.password],
                      decoration: InputDecoration(labelText: _pin ? 'PIN' : 'Password', counterText: ''),
                      onSubmitted: (_) => _busy ? null : _submit(),
                    ),
                    if (_error != null) ...[
                      const SizedBox(height: 12),
                      Container(
                        padding: const EdgeInsets.all(10),
                        decoration: BoxDecoration(color: const Color(0xFFFEF2F2), borderRadius: BorderRadius.circular(8)),
                        child: Text(_error!, style: const TextStyle(color: bad, fontSize: 13)),
                      ),
                    ],
                    const SizedBox(height: 18),
                    FilledButton(
                      onPressed: _busy ? null : _submit,
                      child: _busy
                          ? const SizedBox(
                              width: 20,
                              height: 20,
                              child: CircularProgressIndicator(strokeWidth: 2.4, color: Colors.white),
                            )
                          : const Text('Sign in'),
                    ),
                    const SizedBox(height: 10),
                    Text(
                      _showServer ? 'The address of your RMS server.' : 'Server: ${widget.api.store.server}',
                      textAlign: TextAlign.center,
                      style: const TextStyle(color: muted, fontSize: 12),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
