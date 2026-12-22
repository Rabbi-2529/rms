import 'package:flutter_test/flutter_test.dart';
import 'package:rms_kitchen/tickets.dart';

Map<String, dynamic> kot(int id, String status, {String station = 'kitchen', String at = '2026-12-22T10:00:00Z', List? items}) =>
    {
      'id': id,
      'number': 'K${id.toString().padLeft(4, '0')}',
      'status': status,
      'station': station,
      'created_at': at,
      'order_type': 'dine_in',
      'table_name': 'T$id',
      'items': items ?? [],
    };

void main() {
  test('a ticket leaves the screen once served or cancelled', () {
    var list = [kot(1, 'new'), kot(2, 'preparing')];
    list = upsert(list, kot(1, 'preparing'));
    expect(list.firstWhere((k) => k['id'] == 1)['status'], 'preparing');
    list = upsert(list, kot(2, 'served'));
    expect(list.map((k) => k['id']), [1]);
    list = upsert(list, kot(3, 'new'));
    expect(list.length, 2);
    list = upsert(list, kot(3, 'cancelled'));
    expect(list.length, 1);
  });

  test('columns are filtered by station and oldest first', () {
    final list = [
      kot(1, 'new', at: '2026-12-22T10:05:00Z'),
      kot(2, 'new', at: '2026-12-22T10:01:00Z'),
      kot(3, 'new', station: 'bar'),
      kot(4, 'ready'),
    ];
    expect(column(list, 'new', '').map((k) => k['id']), [3, 2, 1]);
    expect(column(list, 'new', 'kitchen').map((k) => k['id']), [2, 1]);
    expect(column(list, 'ready', 'bar'), isEmpty);
  });

  test('only cooks start and finish tickets; anyone may mark ready ones served', () {
    expect(canMove('chef', 'new'), isTrue);
    expect(canMove('waiter', 'new'), isFalse);
    expect(canMove('cashier', 'preparing'), isFalse);
    expect(canMove('waiter', 'ready'), isTrue);
    expect(nextStep['new']!.$1, 'preparing');
    expect(nextStep['ready']!.$2, 'Served');
  });

  test('age in minutes, never negative', () {
    final k = kot(1, 'new', at: '2026-12-22T10:00:00Z');
    expect(ageMinutes(k, DateTime.utc(2026, 12, 22, 10, 17, 40)), 17);
    expect(ageMinutes(k, DateTime.utc(2026, 12, 22, 9, 59)), 0);
  });

  test('long ages read in hours and days', () {
    expect(ageText(7), '7 min');
    expect(ageText(65), '1 h 5 min');
    expect(ageText(120), '2 h');
    expect(ageText(1582), '1 day');
    expect(ageText(3000), '2 days');
  });

  test('ticket title says the table, or takeaway / delivery', () {
    expect(ticketTitle(kot(4, 'new')), 'Table T4');
    expect(ticketTitle({'order_type': 'takeaway', 'table_name': ''}), 'Takeaway');
    expect(ticketTitle({'order_type': 'delivery'}), 'Delivery');
  });

  test('dish totals count new and preparing tickets, skip voided items', () {
    final list = [
      kot(
        1,
        'new',
        items: [
          {'name': 'Beef Burger', 'quantity': 2, 'status': 'new'},
          {'name': 'Cold Coffee', 'quantity': 1, 'status': 'void'},
        ],
      ),
      kot(
        2,
        'preparing',
        items: [
          {'name': 'Beef Burger', 'quantity': 1, 'status': 'preparing'},
          {'name': 'Garlic Bread', 'quantity': 1, 'status': 'preparing'},
        ],
      ),
      kot(
        3,
        'ready',
        items: [
          {'name': 'Garlic Bread', 'quantity': 5, 'status': 'ready'},
        ],
      ),
    ];
    expect(itemTotals(list, ''), [('Beef Burger', 3), ('Garlic Bread', 1)]);
    expect(itemTotals(list, 'bar'), isEmpty);
  });
}
