import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

import 'screens/pos_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final store = await Store.open('ThingBD POS');
  runApp(PosApp(api: Api(store)));
}

class PosApp extends StatefulWidget {
  const PosApp({super.key, required this.api});

  final Api api;

  @override
  State<PosApp> createState() => _PosAppState();
}

class _PosAppState extends State<PosApp> {
  final _nav = GlobalKey<NavigatorState>();
  late bool signedIn = widget.api.store.signedIn;

  @override
  void initState() {
    super.initState();
    widget.api.onSignedOut = () {
      if (mounted) setState(() => signedIn = false);
    };
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      navigatorKey: _nav,
      title: 'ThingBD POS',
      debugShowCheckedModeBanner: false,
      theme: appTheme(),
      home: signedIn
          ? PosScreen(api: widget.api, onSignedOut: () => setState(() => signedIn = false))
          : LoginScreen(api: widget.api, appName: 'POS for Windows', onSignedIn: () => setState(() => signedIn = true)),
    );
  }
}
