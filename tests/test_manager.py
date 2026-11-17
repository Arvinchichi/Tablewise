"""The manager workspace: shift summary, to-do list, ledger, timeline, tables, insight."""
import unittest

from support import ApiCase, local_iso, next_local


class ManagerTests(ApiCase):
    def test_dashboard_describes_the_current_shift(self):
        data = self.call('dashboard', user=self.manager)
        self.assertEqual(data['restaurant']['name'], 'Jade & Juniper')
        self.assertEqual(data['managers'], ['Jamie Wong', 'Robin Chan'])
        self.assertEqual(data['today']['bookings'], 1, 'the un-actioned booking past its start is part of today')
        self.assertEqual(data['today']['guests'], 4)
        self.assertEqual(data['today']['seats_total'], 26)
        self.assertEqual(data['today']['pending'], 1)
        self.assertEqual([p['label'] for p in data['today']['periods']], ['Lunch', 'Dinner'])
        self.assertEqual((data['flagged_customers'], data['customers']), (1, 1))
        self.assertNotIn('user_id', data)

    def test_todo_list_puts_late_and_unrecorded_bookings_first(self):
        self.unresolved_booking(table=4)
        kinds = [a['kind'] for a in self.call('actions', user=self.manager)['actions']]
        self.assertEqual(kinds[:2], ['late', 'unresolved'])
        late = self.call('actions', user=self.manager)['actions'][0]
        self.assertIn('min past start', late['fact'])
        self.assertEqual(late['action']['status'], 'attended')
        self.assertTrue(late['advice'])

    def test_outcomes_can_only_be_recorded_inside_their_window(self):
        started = self.insert("INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(3,6,?,?,2)",
                              (self.minutes_ago(30), (self.minutes_ago(-60))))
        self.expect(409, self.call, 'status', {'id': started, 'status': 'no_show'}, self.manager)
        self.call('status', {'id': started, 'status': 'attended'}, self.manager)
        self.expect(409, self.call, 'status', {'id': started, 'status': 'no_show'}, self.manager)
        self.assertEqual(self.call('reservations/%d' % started, user=self.manager)['reservation']['attendance'][0]['outcome'], 'attended')

    def test_ledger_filters_and_reports_the_full_total(self):
        rows = self.call('reservations', {'limit': 2}, self.manager, method='GET')
        self.assertEqual(len(rows['reservations']), 2)
        self.assertEqual(rows['total'], 7, 'total counts every match, not just the page')
        self.assertEqual({r['restaurant'] for r in self.call('reservations', user=self.manager)['reservations']}, {'Jade & Juniper'})
        self.assertEqual(self.call('reservations', {'status': 'cancelled'}, self.manager, method='GET')['reservations'], [])
        self.assertTrue(all(r['label'] == 'T02' for r in self.call('reservations', {'table_id': 2}, self.manager, method='GET')['reservations']))
        self.expect(400, self.call, 'reservations', {'scope': 'bogus'}, self.manager, method='GET')

    def test_timeline_places_bookings_on_tables_and_flags_tight_turnarounds(self):
        day = local_iso(12, 0, 3)
        first = self.insert('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(3,5,?,?,2)',
                            (day, local_iso(13, 0, 3)))
        second = self.insert('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(3,5,?,?,2)',
                             (local_iso(13, 5, 3), local_iso(14, 5, 3)))
        view = self.call('timeline', {'date': day[:10]}, self.manager, method='GET')
        self.assertEqual(len(view['tables']), 6)
        placements = {b['id']: b for b in view['bookings']}
        self.assertIn(first, placements)
        self.assertIn(second, placements)
        self.assertIn([first, second, 5], view['tight'], 'only five minutes to clear the table')
        self.assertTrue(all(pair[2] < 15 for pair in view['tight']), 'a long gap is not a tight turn')
        self.assertEqual(placements[first]['start_local'], '12:00')
        self.assertEqual(placements[first]['label'], 'T05')

    def test_tables_can_be_edited_but_not_hidden_while_booked(self):
        self.call('tables/6', {'label': 'T06', 'capacity': 10}, method='PATCH', user=self.manager)
        self.assertEqual([t for t in self.call('dashboard', user=self.manager)['tables'] if t['label'] == 'T06'][0]['capacity'], 10)
        self.expect(409, self.call, 'tables/2', {'active': False}, method='PATCH', user=self.manager)
        self.call('tables/6', {'active': False}, method='PATCH', user=self.manager)
        available = [t['label'] for t in self.call('availability', {'restaurant_id': 1, 'start_at': local_iso(12, 0, 3), 'party_size': 4, 'duration': 60})['tables']]
        self.assertNotIn('T06', available)
        self.assertFalse([t for t in self.call('dashboard', user=self.manager)['tables'] if t['label'] == 'T06'][0]['active'])

    def test_insight_window_adds_up(self):
        data = self.call('insights', {'days': 30}, self.manager, method='GET')
        self.assertEqual(data['totals']['bookings'], sum(row['bookings'] for row in data['series']))
        self.assertEqual(data['totals']['bookings'], sum(band['bookings'] for band in data['party_bands']))
        self.assertEqual(data['totals']['no_shows'], 2)
        self.assertEqual(data['sources'], [{'source': 'online', 'count': data['totals']['bookings']}])
        self.assertEqual(data['rule']['ratio'], 0.3)

    def test_waiting_list_requests_can_be_notified(self):
        requests = self.call('waitlist', user=self.manager)['requests']
        self.assertEqual([r['guest'] for r in requests], ['Taylor Lee'])
        self.call('waitlist/%d/notify' % requests[0]['id'], method='POST', user=self.manager)
        self.assertEqual(self.call('waitlist', user=self.manager)['requests'][0]['status'], 'notified')
        self.expect(409, self.call, 'waitlist/%d/notify' % requests[0]['id'], method='POST', user=self.manager)

    def test_closed_weekday_offers_no_slots(self):
        monday = next_local(0, restaurant=3)
        view = self.call('restaurants/3', {'date': monday.isoformat()}, self.customer, method='GET')
        self.assertEqual(view['slots'], [])
        self.assertEqual([p for p in view['service_periods'] if p['weekday'] == 0], [], 'Sora Dining is closed on Mondays')


if __name__ == '__main__':
    unittest.main()
