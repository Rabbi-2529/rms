# rms_shared

Code shared by the ThingBD Flutter apps (`../pos_desktop`, `../kitchen_display`, and the apps still to come).

- `api.dart`: REST calls with the sign-in token. It renews the token by itself and reports "offline".
- `live.dart`: the branch's live events over `/ws/branch/<id>/`. It reconnects by itself.
- `store.dart`: settings, sign-in and offline copies saved as one JSON file per app.
- `login_screen.dart`: password or PIN sign-in, the server address, and the branch choice. Each app passes its name and the roles it allows.
- `printing.dart`: plain-text printing on the PC's default Windows printer.
- `ui.dart`: colours (the logo purple), theme, money format, and small widgets.

Apps use it with a path dependency:

```yaml
dependencies:
  rms_shared:
    path: ../rms_shared
```
