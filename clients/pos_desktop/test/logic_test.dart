import 'package:flutter_test/flutter_test.dart';
import 'package:rms_shared/rms_shared.dart';
import 'package:rms_pos/cart.dart';
import 'package:rms_pos/outbox.dart';

void main() {
  final burger = {'id': 4, 'name': 'Beef Burger', 'price': '350.00'};
  final double = {'id': 6, 'name': 'Double', 'price': '480.00'};
  final cheese = {'id': 1, 'name': 'Extra cheese', 'price': '40.00'};

  test('money keeps two decimals and thousands commas', () {
    expect(money(1234.5), '1,234.50');
    expect(money('980'), '980.00');
    expect(money(-12), '-12.00');
    expect(money(null), '0.00');
  });

  test('a line prices its size and extras', () {
    final l = Line(item: burger, variant: double, mods: [cheese], quantity: 2);
    expect(l.unitPrice, 520);
    expect(l.total, 1040);
    expect(l.title, 'Beef Burger (Double)');
    expect(l.toApi(), {
      'menu_item': 4,
      'variant': 6,
      'modifiers': [1],
      'quantity': 2,
      'notes': '',
    });
  });

  test('same item, size and extras join one line; a note keeps it apart', () {
    final a = Line(item: burger, mods: [cheese]);
    expect(a.sameAs(Line(item: burger, mods: [cheese])), isTrue);
    expect(a.sameAs(Line(item: burger)), isFalse);
    expect(a.sameAs(Line(item: burger, mods: [cheese], notes: 'no onion')), isFalse);
  });

  test('saved offline lines come back the same', () {
    final l = Line(item: burger, variant: double, mods: [cheese], quantity: 3, notes: 'well done');
    final back = Line.fromJson(l.toJson());
    expect(back.toApi(), l.toApi());
    expect(back.total, l.total);
  });

  test('bill estimate: service charge only for dine-in when set so', () {
    final settings = {'default_tax_rate': '5.00', 'service_charge_rate': '10.00', 'service_charge_dine_in_only': true};
    final lines = [Line(item: burger, quantity: 2)];
    final dine = Estimate(lines, settings, dineIn: true);
    expect(dine.subtotal, 700);
    expect(dine.service, 70);
    expect(dine.tax, 35);
    expect(dine.total, 805);
    expect(Estimate(lines, settings, dineIn: false).total, 735);
  });

  test('server errors read as one sentence', () {
    expect(errorText({'detail': 'Not allowed.'}, 403), 'Not allowed.');
    expect(
      errorText({
        'table': ['Dine-in orders need a table.'],
      }, 400),
      'Table: Dine-in orders need a table.',
    );
    expect(errorText(['Open your shift before taking payments.'], 400), 'Open your shift before taking payments.');
    expect(errorText(null, 502), 'The server had a problem (502).');
  });

  test('offline order ids are unique and accepted by the server rule', () {
    final a = newRef(), b = newRef();
    expect(a, isNot(b));
    expect(RegExp(r'^[A-Za-z0-9-]{8,64}$').hasMatch(a), isTrue);
  });
}
