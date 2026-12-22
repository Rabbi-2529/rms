# ThingBD POS for Windows (Phase 7)

The cashier's till as a Windows app. It uses the same REST API as the web panel.

## What it does

- **Sign in:** with a password or the 4–6 digit POS PIN. The server address is set behind the server icon on the sign-in screen. Owners and managers choose the branch once.
- **Order types:** dine-in on a table, takeaway and delivery. Tables show free, in use or booked. Open orders of each type are listed on the left.
- **Menu:** photos, categories and search by name or code. Type a code and press Enter to add it. Items with sizes or extras open a choice box, with required and up-to-N rules and a kitchen note.
- **Orders:** save, send to the kitchen (each item shows its kitchen status), and pay with the restaurant's own payment methods. Cash shows the change. Part payments split the bill.
- **Bills:** the bill / receipt prints on this PC's default Windows printer. If the branch has the print agent, KOTs also print there as usual.
- **Shifts:** open and close the shift, with the cash count and the difference.
- **Offline:** without a connection, new orders are kept on this computer. They can be sent to the kitchen and paid in cash, with an offline receipt and kitchen ticket printed here. When the connection is back they go to the server by themselves. Each one carries its own id, so it is never made twice, and a payment is only sent for what is still due. The menu, tables and settings are kept from the last time online.

Keys: **F2** search · **F7** save · **F8** send to kitchen · **F9** pay · **F10** bill / print · **F5** refresh · **Esc** new order.

Not in this app yet (use the web POS): discounts, coupons and points, splitting / merging / moving tables, voiding sent items, refunds, and accepting QR and website orders.

## Files kept on the PC

`%APPDATA%\ThingBD POS\pos.json` holds the server address, the sign-in, the chosen branch, the offline copy of the menu, and the orders waiting to send. Signing out removes the sign-in.

## Develop

Shared code (sign-in screen, server connection, storage, printing, look) is in `../rms_shared`.

Needs Flutter 3.50 or later (`E:\dev\flutter` on the build PC) and Visual Studio Build Tools with the C++ desktop workload.

```powershell
flutter pub get
flutter analyze
flutter test
flutter run -d windows
flutter build windows --release   # → build\windows\x64\runner\Release\
```

To install it on a till PC, copy the whole `Release` folder (the exe needs the files beside it).

The server needs the `client_ref` field on `POST /api/orders/` (added for this app). It lets an offline order be sent again safely.
