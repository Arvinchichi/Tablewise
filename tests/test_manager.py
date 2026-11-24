"""The manager workspace: shift summary, to-do list, ledger, timeline, tables, insight."""
import datetime as dt
import unittest

import app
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

    def test_today_kpi_covers_the_whole_day_not_only_what_is_left(self):
        """The KPI must not shrink as outcomes are recorded (the timeline does not)."""
        recorded = self.unresolved_booking(table=4)  # 11:30-12:30, still booked at 12:40
        before = self.call('dashboard', user=self.manager)['today']
        # Today: the seeded noon sitting (4 guests) plus this one (2); the cancelled
        # evening booking is not trade and must not be counted.
        self.assertEqual((before['bookings'], before['guests']), (2, 6))
        self.assertEqual(before['remaining_bookings'], 0, 'both sittings have already started')
        self.assertEqual(before['seats_used'], 4, 'only the noon sitting is on the floor at 12:40')

        self.call('status', {'id': recorded, 'status': 'attended'}, method='POST', user=self.manager)
        after = self.call('dashboard', user=self.manager)['today']
        self.assertEqual((after['bookings'], after['guests']), (2, 6), 'recording an outcome must not delete the trade')
        self.assertEqual(after['pending'], before['pending'] - 1)
        self.assertEqual(len(self.call('timeline', user=self.manager)['bookings']), after['bookings'],
                         'the KPI and the timeline must describe the same day')

    def test_todo_list_puts_late_and_unrecorded_bookings_first(self):
        self.unresolved_booking(table=4)
        kinds = [a['kind'] for a in self.call('actions', user=self.manager)['actions']]
        self.assertEqual(kinds[:2], ['late', 'unresolved'])
        late = self.call('actions', user=self.manager)['actions'][0]
        self.assertIn('min past start', late['fact'])
        self.assertEqual(late['action']['status'], 'attended')
        self.assertTrue(late['advice'])

    def test_to_do_times_are_on_the_venue_clock(self):
        self.unresolved_booking(table=4)  # 11:30-12:30 local, 03:30-04:30 UTC
        unresolved = [a for a in self.call('actions', user=self.manager)['actions'] if a['kind'] == 'unresolved'][0]
        self.assertTrue(unresolved['fact'].startswith('11:30'), 'the manager reads the venue clock, not UTC: ' + unresolved['fact'])

    def test_outcomes_can_only_be_recorded_inside_their_window(self):
        started = self.insert("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) "
                        "VALUES(3,6,(SELECT restaurant_id FROM dining_tables WHERE id=6),?,?,2)",
                              (self.minutes_ago(30), self.minutes_ago(-60)))
        self.expect(409, self.call, 'status', {'id': started, 'status': 'no_show'}, self.manager)
        self.call('status', {'id': started, 'status': 'attended'}, self.manager)
        self.expect(409, self.call, 'status', {'id': started, 'status': 'no_show'}, self.manager)
        self.assertEqual(self.call('reservations/%d' % started, user=self.manager)['reservation']['attendance'][0]['outcome'], 'attended')

    def test_ledger_filters_and_reports_the_full_total(self):
        rows = self.call('reservations', {'limit': 2}, self.manager, method='GET')
        self.assertEqual(len(rows['reservations']), 2)
        self.assertEqual(rows['total'], 8, 'total counts every match, not just the page')
        self.assertEqual({r['restaurant'] for r in self.call('reservations', user=self.manager)['reservations']}, {'Jade & Juniper'})
        cancelled = self.call('reservations', {'status': 'cancelled'}, self.manager, method='GET')['reservations']
        self.assertTrue(cancelled, 'the seeded cancelled booking is in the ledger')
        self.assertTrue(all(r['status'] == 'cancelled' for r in cancelled))
        self.assertTrue(all(r['label'] == 'T02' for r in self.call('reservations', {'table_id': 2}, self.manager, method='GET')['reservations']))
        self.expect(400, self.call, 'reservations', {'scope': 'bogus'}, self.manager, method='GET')

    def test_ledger_can_filter_one_local_day(self):
        today = local_iso(12, 0, 0)[:10]
        tomorrow = local_iso(12, 0, 1)[:10]
        today_rows = self.call('reservations', {'date': today}, self.manager, method='GET')
        self.assertEqual(today_rows['total'], 2)
        self.assertEqual({row['status'] for row in today_rows['reservations']}, {'booked', 'cancelled'})
        tomorrow_rows = self.call('reservations', {'date': tomorrow}, self.manager, method='GET')
        self.assertEqual(tomorrow_rows['total'], 1)
        self.assertTrue(all(app.to_local(row['start_at'], 480).date().isoformat() == tomorrow
                            for row in tomorrow_rows['reservations']),
                        'the date filter must use the venue clock')
        self.expect(400, self.call, 'reservations', {'date': 'not-a-date'}, self.manager, method='GET')

    def test_timeline_places_bookings_on_tables_and_flags_tight_turnarounds(self):
        day = local_iso(12, 0, 3)
        first = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                        'VALUES(3,5,(SELECT restaurant_id FROM dining_tables WHERE id=5),?,?,2)',
                            (day, local_iso(13, 0, 3)))
        second = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                        'VALUES(3,5,(SELECT restaurant_id FROM dining_tables WHERE id=5),?,?,2)',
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
        # A hidden table is not bookable any more, even though it still has seats.
        self.expect(409, self.call, 'reservations',
                    {'table_id': 6, 'start_at': local_iso(19, 0, 4), 'party_size': 6, 'duration': 60})

    def test_a_new_table_joins_the_floor(self):
        self.call('tables', {'label': 'T07', 'capacity': 4}, method='POST', user=self.manager)
        self.assertIn('T07', [t['label'] for t in self.call('dashboard', user=self.manager)['tables']])
        available = [t['label'] for t in self.call('availability', {
            'restaurant_id': 1, 'start_at': local_iso(12, 0, 4), 'party_size': 4, 'duration': 60})['tables']]
        self.assertIn('T07', available, 'a new table is bookable straight away')

    def test_insight_window_adds_up(self):
        data = self.call('insights', {'days': 30}, self.manager, method='GET')
        self.assertEqual(data['totals']['bookings'], sum(row['bookings'] for row in data['series']))
        self.assertEqual(data['totals']['bookings'], sum(band['bookings'] for band in data['party_bands']))
        self.assertEqual(data['totals']['no_shows'], 2)
        self.assertEqual({row['source']: row['count'] for row in data['sources']},
                         {'online': 3, 'phone': 2, 'walk_in': 1}, 'the demo venue takes bookings from all three channels')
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


class ConfirmationTests(ApiCase):
    def test_flagged_booking_can_be_confirmed_and_leaves_the_to_do_list(self):
        rid = self.book(table=4, hour=19, days=0, duration=60)
        tasks = [a for a in self.call('actions', user=self.manager)['actions'] if a['kind'] == 'flagged']
        self.assertTrue(tasks, 'the recurring no-show guest must raise a confirmation task')
        task = tasks[0]
        self.assertEqual(task['reservation_id'], rid)
        self.assertEqual(task['action']['status'], 'confirmed')

        self.call('reservations/%d' % task['reservation_id'], {'confirmed': True}, method='PATCH', user=self.manager)
        after = self.call('actions', user=self.manager)
        self.assertNotIn(task['reservation_id'], [a['reservation_id'] for a in after['actions']])
        done = {row['id']: row for row in after['done']}
        self.assertIn(task['reservation_id'], done)
        self.assertTrue(done[task['reservation_id']]['confirmed_at'])

        booking = self.call('reservations/%d' % task['reservation_id'], user=self.manager)['reservation']
        self.assertTrue(booking['confirmed'])
        self.assertTrue(self.call('reservations/%d' % task['reservation_id'], user=self.customer)['reservation']['confirmed'],
                        'the guest must be able to see that the restaurant confirmed')

        self.call('reservations/%d' % task['reservation_id'], {'confirmed': False}, method='PATCH', user=self.manager)
        self.assertIn(task['reservation_id'], [a['reservation_id'] for a in self.call('actions', user=self.manager)['actions']])

    def test_only_a_manager_of_that_venue_can_confirm_and_only_before_it_starts(self):
        future = self.book(table=4, hour=19, days=2, duration=60)
        self.expect(403, self.call, 'reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.customer)
        self.expect(403, self.call, 'reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.other_manager)
        self.call('reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.manager)

        started = [b for b in self.call('timeline', user=self.manager, method='GET')['bookings'] if b['status'] == 'booked'][0]
        self.expect(409, self.call, 'reservations/%d' % started['id'], {'confirmed': True}, method='PATCH', user=self.manager)

    def test_cancelled_bookings_are_folded_into_the_same_list(self):
        rid = self.book(table=5, hour=19, days=0, duration=90)
        self.call('status', {'id': rid, 'status': 'cancelled'}, self.manager)
        done = self.call('actions', user=self.manager)['done']
        row = [item for item in done if item['id'] == rid][0]
        self.assertEqual(row['status'], 'cancelled')
        self.assertNotIn(rid, [a['reservation_id'] for a in self.call('actions', user=self.manager)['actions']])


class InsightWindowTests(ApiCase):
    def test_window_is_chosen_not_fixed(self):
        week = self.call('insights', {'days': 7}, self.manager, method='GET')
        self.assertEqual(len(week['series']), 7)
        self.assertEqual(len({row['date'] for row in week['series']}), 7)
        self.assertLessEqual(week['series'][-1]['date'], week['to'])

        custom = self.call('insights', {'from': '2026-01-01', 'to': '2026-01-10'}, self.manager, method='GET')
        self.assertEqual([row['date'] for row in custom['series']][:1], ['2026-01-01'])
        self.assertEqual([row['date'] for row in custom['series']][-1:], ['2026-01-10'])
        self.assertEqual(len(custom['series']), 10, 'quiet days are still points on the line')
        self.assertEqual(custom['totals']['bookings'], 0)

        self.expect(400, self.call, 'insights', {'from': '2026-02-01', 'to': '2026-01-01'}, self.manager, method='GET')
        self.expect(400, self.call, 'insights', {'from': '2020-01-01', 'to': '2026-01-01'}, self.manager, method='GET')
        self.expect(400, self.call, 'insights', {'days': 1}, self.manager, method='GET')

    def test_series_fills_quiet_days(self):
        data = self.call('insights', {'days': 30}, self.manager, method='GET')
        self.assertEqual(len(data['series']), 30)
        self.assertTrue(any(row['bookings'] == 0 for row in data['series']), 'a gap must be a zero, not a skipped day')
        dates = [dt.date.fromisoformat(row['date']) for row in data['series']]
        self.assertEqual((dates[-1] - dates[0]).days, 29)
        self.assertEqual([(b - a).days for a, b in zip(dates, dates[1:])], [1] * 29)

    def test_rates_are_reported_next_to_counts(self):
        data = self.call('insights', {'days': 30}, self.manager, method='GET')
        totals = data['totals']
        self.assertEqual(totals['completed'], totals['attended'] + totals['no_shows'])
        self.assertAlmostEqual(totals['no_show_rate'], totals['no_shows'] / totals['completed'])
        self.assertAlmostEqual(sum(row['share'] for row in data['sources']), 1.0, places=6)
        self.assertEqual(sum(row['count'] for row in data['sources']), totals['bookings'])
        for band in data['party_bands']:
            self.assertLessEqual(band['completed'], band['bookings'])
            if band['completed']:
                self.assertAlmostEqual(band['rate'], band['no_shows'] / band['completed'])
            else:
                self.assertIsNone(band['rate'], 'no completed bookings means no rate to quote')


class ServiceWindowTests(ApiCase):
    def test_no_stored_booking_sits_outside_service_hours(self):
        db = app.connect()
        try:
            rows = db.execute('SELECT r.id,r.start_at,r.end_at,t.restaurant_id FROM reservations r '
                              'JOIN dining_tables t ON t.id=r.table_id').fetchall()
            for row in rows:
                self.assertIsNotNone(app.service_period_for(db, row['restaurant_id'], row['start_at'], row['end_at']),
                                     'reservation %d (%s) is outside service hours' % (row['id'], row['start_at']))
        finally:
            db.close()


if __name__ == '__main__':
    unittest.main()
