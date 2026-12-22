# ThingBD apps: ready to install

Built from the code in `clients/` (Flutter 3.50.4) on 22 December 2026.

| File | For | How to install |
|---|---|---|
| `ThingBD-POS-Windows.zip` | Cashier till (Windows 10/11, 64-bit) | Unzip the whole folder anywhere and run `rms_pos.exe`. Keep the files beside it. |
| `ThingBD-Kitchen-Windows.zip` | Kitchen screen on a PC | Unzip the whole folder and run `rms_kitchen.exe`. |
| `ThingBD-Kitchen-Android.apk` | Kitchen screen on an Android tablet (Android 7+) | Copy it to the tablet and open it. Android asks once to allow installing apps from that source. |

On first start, press the server icon on the sign-in screen and enter the server address, for example
`http://192.168.0.10:8001` on the shop network (not `localhost` on a tablet). Then sign in with a password or the POS PIN.

Notes:

- Windows may show "Windows protected your PC" because the apps are not code-signed yet: choose **More info → Run anyway**.
- The Android app is signed with a development key. That is fine for the restaurant's own tablets, but it cannot go on Google Play until it is signed with the restaurant's own key.

SHA-256 checksums:

```
c93540f3ac47b2a69546e5f26bba992c77cbd478ca4695c9353f8f0e98fd02fe  ThingBD-POS-Windows.zip
a75577734f9170a8bdca8d74591baf99d13133cac5e692364d818bbe743baee5  ThingBD-Kitchen-Windows.zip
44f47946cb2d00de4e6c39b773108d605db81448d0c9c4a3756e9213197b7f9b  ThingBD-Kitchen-Android.apk
```

What each app does: see `clients/pos_desktop/README.md` and `clients/kitchen_display/README.md`.
