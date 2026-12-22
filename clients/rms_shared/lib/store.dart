// What the POS keeps on this computer between runs: the server address, the sign-in,
// the chosen branch, a copy of the menu and tables for offline use, and orders saved offline.
import 'dart:convert';
import 'dart:io';

class Store {
  Store._(this._file, this._data);

  final File _file;
  final Map<String, dynamic> _data;

  /// [folder] is the app's own folder name, e.g. "ThingBD POS".
  static Future<Store> open(String folder) async {
    final dir = Directory('${_baseFolder()}${Platform.pathSeparator}$folder');
    await dir.create(recursive: true);
    final file = File('${dir.path}${Platform.pathSeparator}pos.json');
    Map<String, dynamic> data = {};
    if (await file.exists()) {
      try {
        data = Map<String, dynamic>.from(jsonDecode(await file.readAsString()) as Map);
      } catch (_) {
        // a damaged file: keep a copy for support and start clean
        await file.copy('${file.path}.broken');
      }
    }
    return Store._(file, data);
  }

  /// Windows: %APPDATA%. Android: the app's private files folder (beside its cache folder).
  static String _baseFolder() {
    if (Platform.isAndroid) return '${Directory.systemTemp.parent.path}${Platform.pathSeparator}files';
    return Platform.environment['APPDATA'] ?? Platform.environment['HOME'] ?? Directory.systemTemp.path;
  }

  Future<void>? _writing;
  bool _again = false;

  /// Saves to disk; several quick changes become one write.
  Future<void> save() async {
    if (_writing != null) {
      _again = true;
      return _writing;
    }
    _writing = () async {
      do {
        _again = false;
        final tmp = File('${_file.path}.tmp');
        await tmp.writeAsString(jsonEncode(_data), flush: true);
        await tmp.rename(_file.path);
      } while (_again);
    }();
    try {
      await _writing;
    } finally {
      _writing = null;
    }
  }

  String get dataFolder => _file.parent.path;

  // ---------------------------------------------------------------- server
  String get server => (_data['server'] as String?) ?? 'http://localhost:8001';
  set server(String v) => _data['server'] = v.trim().replaceAll(RegExp(r'/+$'), '');

  String get lastUsername => (_data['last_username'] as String?) ?? '';
  set lastUsername(String v) => _data['last_username'] = v;

  // ---------------------------------------------------------------- sign-in
  String? get access => _data['access'] as String?;
  String? get refresh => _data['refresh'] as String?;
  Map<String, dynamic>? get user => (_data['user'] as Map?)?.cast<String, dynamic>();

  void signIn(String access, String refresh, Map<String, dynamic> user) {
    _data['access'] = access;
    _data['refresh'] = refresh;
    _data['user'] = user;
    if (user['branch'] != null) {
      _data['branch'] = user['branch'];
      _data['branch_name'] = user['branch_name'];
    }
  }

  void setTokens(String access, String? refresh) {
    _data['access'] = access;
    if (refresh != null) _data['refresh'] = refresh;
  }

  void signOut() {
    for (final k in ['access', 'refresh', 'user', 'branch', 'branch_name']) {
      _data.remove(k);
    }
  }

  bool get signedIn => access != null && user != null;

  // ---------------------------------------------------------------- branch
  int? get branchId => _data['branch'] as int?;
  String get branchName => (_data['branch_name'] as String?) ?? '';
  void setBranch(int id, String name) {
    _data['branch'] = id;
    _data['branch_name'] = name;
  }

  // ---------------------------------------------------------------- offline copy
  Map<String, dynamic>? cached(String key) => (_data['cache_$key'] as Map?)?.cast<String, dynamic>();
  void keep(String key, Map<String, dynamic> value) => _data['cache_$key'] = value;

  // ---------------------------------------------------------------- offline orders
  List<Map<String, dynamic>> get outbox =>
      ((_data['outbox'] as List?) ?? const []).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  set outbox(List<Map<String, dynamic>> v) => _data['outbox'] = v;

  int nextOfflineNumber() {
    final n = ((_data['offline_counter'] as int?) ?? 0) + 1;
    _data['offline_counter'] = n;
    return n;
  }
}
