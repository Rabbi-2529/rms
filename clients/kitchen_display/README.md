# ThingBD Kitchen Display (Phase 7)

The kitchen screen as an app for a Windows PC or an Android tablet. It uses the same REST API and live connection as the web panel's Kitchen page.

## What it does

- **Sign in:** with a password or the POS PIN. Chefs, owners and managers can move tickets. Cashiers and waiters can open it to watch the kitchen and mark ready food as served.
- **Three columns:** New, Preparing and Ready, oldest ticket first. On a narrow tablet the columns become tabs.
- **Ticket cards:** each shows the table (or Takeaway / Delivery), the order number and ticket number, its age, and the dishes with their extras and kitchen notes. Voided items are crossed out.
- **Ages:** a ticket turns amber after 10 minutes and red after 15. Long ages read "1 h 5 min" or "2 days".
- **One button per ticket:** Start → Ready → Served. Each move waits 3 seconds with an **Undo** button, because the server only lets tickets move forward.
- **Live updates:** new tickets appear by themselves with a sound and a glow, and changes made on other screens show at once. If the connection drops, the pill shows "Reconnecting". The app keeps trying and reloads the list when it is back, and it also refreshes every minute as a safety net.
- **Stations:** All / Kitchen / Bar / Grill… The choice is remembered on this device.
- **Dish totals (T):** how many of each dish are still to cook across the open tickets. Useful for cooking in batches.
- **Sound:** can be turned on or off (remembered on this device).
- **Print:** on Windows, the print button sends a ticket to the PC's default printer.
- **Screen:** stays awake while the app is open (Windows and Android).

Keys (Windows): **F5** refresh · **T** dish totals.

## Files kept on the device

The server address, the sign-in, the branch and the station / sound choices. On Windows they are in `%APPDATA%\ThingBD Kitchen\pos.json`; on Android they are in the app's private storage. Signing out removes the sign-in.

## Develop

Shared code (sign-in screen, server connection, live connection, storage, look) is in `../rms_shared`.

```powershell
flutter pub get
flutter analyze
flutter test
flutter run -d windows
flutter build windows --release   # → build\windows\x64\runner\Release\
flutter build apk --release       # Android tablet → build\app\outputs\flutter-apk\app-release.apk
```

### Android tablet

- **Install:** copy `app-release.apk` to the tablet and open it. Android asks once to allow installing apps from that source.
- **Signing:** this build is signed with this PC's development key. That is fine for the restaurant's own tablets, but later updates must be built on the same PC, or the tablet refuses them until the old app is removed. Publishing on Google Play needs the restaurant's own signing key (`android/key.properties`), which is set up before release.
- **Sound:** new tickets beep through Android's notification sound, so keep the tablet's notification volume up.
- **Build PC:** Gradle keeps its downloads in `E:\dev\gradle` (the `GRADLE_USER_HOME` setting). The Android NDK (2.2 GB) is installed in the Android SDK on C:.

On Android the server address must be the PC's address on the shop network (for example `http://192.168.0.10:8001`), not `localhost`. For a test server on the PC, that means running it on the network (`python manage.py runserver 0.0.0.0:8001`) and adding the PC's address to `DJANGO_ALLOWED_HOSTS` in `backend/.env`. The Android app allows plain `http://` for the shop network; use `https://` when the server is on the internet.
