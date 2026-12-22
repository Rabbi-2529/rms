import 'package:material_ui/material_ui.dart';
import 'package:rms_shared/rms_shared.dart';

import 'kitchen_screen.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  final store = await Store.open('ThingBD Kitchen');
  runApp(KitchenApp(api: Api(store)));
}

/// Roles that may sign in here (chefs, plus owners and managers who check the kitchen).
const kitchenAppRoles = {'owner', 'manager', 'chef', 'cashier', 'waiter'};

class KitchenApp extends StatefulWidget {
  const KitchenApp({super.key, required this.api});

  final Api api;

  @override
  State<KitchenApp> createState() => _KitchenAppState();
}

class _KitchenAppState extends State<KitchenApp> {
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
      title: 'ThingBD Kitchen',
      debugShowCheckedModeBanner: false,
      theme: appTheme(),
      home: signedIn
          ? KitchenScreen(api: widget.api, onSignedOut: () => setState(() => signedIn = false))
          : LoginScreen(
              api: widget.api,
              appName: 'Kitchen Display',
              roles: (kitchenAppRoles, 'This account cannot open the kitchen display.'),
              onSignedIn: () => setState(() => signedIn = true),
            ),
    );
  }
}
