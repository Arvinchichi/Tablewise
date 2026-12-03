"""The manager workspace: shift summary, to-do list, ledger, timeline, tables, insight."""
import datetime as dt
import unittest

import app
from support import ApiCase, local_iso, next_local


class ManagerTests(ApiCase):
    def test_dashboard_describes_the_current_shift(self):
        before = self.call('dashboard', user=self.manager)
        self.assertEqual(before['restaurant']['name'], 'Jade & Juniper')
        self.assertEqual(before['managers'], ['Jamie Wong', 'Robin Chan'])
        self.assertEqual([p['label'] for p in before['today']['periods']], ['Lunch', 'Dinner'])
        self.assertEqual(before['today']['seats_total'],
                         self.scalar('SELECT COALESCE(SUM(capacity),0) FROM dining_tables WHERE restaurant_id=1 AND active=1'))
        self.assertNotIn('user_id', before)

        # A sitting that started and was never resolved is part of today's shift,
        # even though there is nothing left to sell on it.
        self.unresolved_booking(table=self.own_table('T90'))
        after = self.call('dashboard', user=self.manager)['today']
        self.assertEqual(after['bookings'], before['today']['bookings'] + 1)
        self.assertEqual(after['guests'], before['today']['guests'] + 2)
        self.assertEqual(after['pending'], before['today']['pending'] + 1)
        self.assertEqual(after['remaining_bookings'], before['today']['remaining_bookings'],
                         'a sitting that already started is not remaining trade')

    def test_today_kpi_covers_the_whole_day_not_only_what_is_left(self):
        """The KPI must not shrink as outcomes are recorded (the timeline does not)."""
        before = self.call('dashboard', user=self.manager)['today']
        recorded = self.unresolved_booking(table=self.own_table('T90'))  # ended ten minutes ago
        during = self.call('dashboard', user=self.manager)['today']
        self.assertEqual((during['bookings'], during['guests']), (before['bookings'] + 1, before['guests'] + 2))
        self.assertEqual(during['remaining_bookings'], before['remaining_bookings'],
                         'a sitting that has ended is not remaining trade')
        self.assertEqual(during['seats_used'], before['seats_used'],
                         'nobody is on the floor of a sitting that ended ten minutes ago')

        self.call('status', {'id': recorded, 'status': 'attended'}, method='POST', user=self.manager)
        after = self.call('dashboard', user=self.manager)['today']
        self.assertEqual((after['bookings'], after['guests']), (during['bookings'], during['guests']),
                         'recording an outcome must not delete the trade')
        self.assertEqual(after['pending'], during['pending'] - 1)
        self.assertEqual(len(self.call('timeline', user=self.manager)['bookings']), after['bookings'],
                         'the KPI and the timeline must describe the same day')

    def test_todo_list_puts_late_and_unrecorded_bookings_first(self):
        # Two sittings that both need an answer now: one started twenty minutes ago
        # (late), one ended ten minutes ago (unresolved).
        late_table = self.own_table('T90')
        late = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                           'VALUES(3,?,(SELECT restaurant_id FROM dining_tables WHERE id=?),?,?,2)',
                           (late_table, late_table, local_iso(12, 20, 0), local_iso(13, 50, 0)))
        ended = self.unresolved_booking(table=self.own_table('T91'))
        actions = self.call('actions', user=self.manager)['actions']
        kinds = [a['kind'] for a in actions]
        by_booking = {a['reservation_id']: (index, a) for index, a in enumerate(actions)}
        self.assertEqual(by_booking[late][1]['kind'], 'late', kinds)
        self.assertEqual(by_booking[ended][1]['kind'], 'unresolved', kinds)
        self.assertLess(by_booking[late][0], by_booking[ended][0],
                        'a late arrival comes before a sitting that already ended')
        self.assertIn('min past start', by_booking[late][1]['fact'])
        self.assertEqual(by_booking[late][1]['action']['status'], 'attended')
        self.assertTrue(by_booking[late][1]['advice'])
        advisory = [i for i, kind in enumerate(kinds) if kind not in ('late', 'unresolved')]
        self.assertTrue(not advisory or advisory[0] > by_booking[ended][0],
                        'nothing advisory may sit above a booking that needs an answer: ' + str(kinds))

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
        full = self.call('reservations', {'limit': 500}, self.manager, method='GET')
        self.assertEqual(rows['total'], self.scalar('SELECT COUNT(*) FROM reservations WHERE restaurant_id=1'),
                         'total counts every match, not just the page')
        self.assertEqual(len(full['reservations']), min(rows['total'], 500),
                         'the page is capped by the limit, the total is not')
        self.assertEqual({r['restaurant'] for r in full['reservations']}, {'Jade & Juniper'})

        table = self.own_table('T90')
        mine = self.book(table=table, hour=19, days=3, duration=90)
        self.call('status', {'id': mine, 'status': 'cancelled'}, self.manager)
        cancelled = self.call('reservations', {'status': 'cancelled', 'limit': 500}, self.manager, method='GET')['reservations']
        self.assertIn(mine, [r['id'] for r in cancelled])
        self.assertTrue(all(r['status'] == 'cancelled' for r in cancelled))
        by_table = self.call('reservations', {'table_id': table, 'limit': 500}, self.manager, method='GET')['reservations']
        self.assertEqual([r['id'] for r in by_table], [mine], 'the table filter returns exactly that table')
        self.assertEqual({r['label'] for r in by_table}, {'T90'})
        self.expect(400, self.call, 'reservations', {'scope': 'bogus'}, self.manager, method='GET')

    def test_ledger_can_filter_one_local_day(self):
        today = local_iso(12, 0, 0)[:10]
        tomorrow = local_iso(12, 0, 1)[:10]
        table = self.own_table('T90')
        tonight = self.book(table=table, hour=19, days=0, duration=90)
        tomorrow_night = self.book(table=table, hour=19, days=1, duration=90)
        today_rows = self.call('reservations', {'date': today, 'limit': 500}, self.manager, method='GET')
        ids = [row['id'] for row in today_rows['reservations']]
        self.assertIn(tonight, ids)
        self.assertNotIn(tomorrow_night, ids)
        self.assertEqual(today_rows['total'], len(ids))
        self.assertTrue(all(app.to_local(row['start_at'], 480).date().isoformat() == today
                            for row in today_rows['reservations']),
                        'the date filter must use the venue clock')
        tomorrow_rows = self.call('reservations', {'date': tomorrow, 'limit': 500}, self.manager, method='GET')
        self.assertIn(tomorrow_night, [row['id'] for row in tomorrow_rows['reservations']])
        self.assertNotIn(tonight, [row['id'] for row in tomorrow_rows['reservations']])
        self.expect(400, self.call, 'reservations', {'date': 'not-a-date'}, self.manager, method='GET')

    def test_timeline_places_bookings_on_tables_and_flags_tight_turnarounds(self):
        # Its own table, so the two sittings that hand over with five minutes to
        # spare are the only thing on it: the demo data must not decide whether
        # this scenario can be staged at all.
        table = self.own_table('T90', capacity=4)
        day = local_iso(12, 0, 3)
        first = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                        'VALUES(3,?,(SELECT restaurant_id FROM dining_tables WHERE id=?),?,?,2)',
                            (table, table, day, local_iso(13, 0, 3)))
        second = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                        'VALUES(3,?,(SELECT restaurant_id FROM dining_tables WHERE id=?),?,?,2)',
                             (table, table, local_iso(13, 5, 3), local_iso(14, 5, 3)))
        view = self.call('timeline', {'date': day[:10]}, self.manager, method='GET')
        self.assertEqual(len(view['tables']), self.scalar('SELECT COUNT(*) FROM dining_tables WHERE restaurant_id=1'),
                         'the timeline lists the whole floor, including the table this test added')
        placements = {b['id']: b for b in view['bookings']}
        self.assertIn(first, placements)
        self.assertIn(second, placements)
        self.assertIn([first, second, 5], view['tight'], 'only five minutes to clear the table')
        self.assertTrue(all(pair[2] < 15 for pair in view['tight']), 'a long gap is not a tight turn')
        self.assertEqual(placements[first]['start_local'], '12:00')
        self.assertEqual(placements[first]['label'], 'T90')

    def test_tables_can_be_edited_but_not_hidden_while_booked(self):
        table = self.own_table('T90', capacity=4)
        self.call('tables/%d' % table, {'label': 'T91', 'capacity': 10}, method='PATCH', user=self.manager)
        self.assertEqual([t for t in self.call('dashboard', user=self.manager)['tables'] if t['id'] == table][0]['capacity'], 10)
        booked = self.book(table=table, hour=19, days=3, party=6, duration=90)
        self.expect(409, self.call, 'tables/%d' % table, {'active': False}, method='PATCH', user=self.manager)
        # The lock is about the bookings, not about the table: once the only
        # sitting is cancelled the table can leave the floor.
        self.call('status', {'id': booked, 'status': 'cancelled'}, self.manager)
        self.call('tables/%d' % table, {'active': False}, method='PATCH', user=self.manager)
        available = [t['label'] for t in self.call('availability', {'restaurant_id': 1, 'start_at': local_iso(12, 0, 3), 'party_size': 4, 'duration': 60})['tables']]
        self.assertNotIn('T91', available)
        self.assertFalse([t for t in self.call('dashboard', user=self.manager)['tables'] if t['id'] == table][0]['active'])
        # A hidden table is not bookable any more, even though it still has seats.
        self.expect(409, self.call, 'reservations',
                    {'table_id': table, 'start_at': local_iso(19, 0, 4), 'party_size': 6, 'duration': 60})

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
        self.assertEqual(sum(row['count'] for row in data['sources']), data['totals']['bookings'],
                         'the channel breakdown has to account for every booking')
        self.assertEqual(data['totals']['completed'], data['totals']['attended'] + data['totals']['no_shows'])
        self.assertEqual(data['rule']['ratio'], app.NO_SHOW_RATIO)
        self.assertEqual(data['rule']['min_samples'], app.NO_SHOW_MIN_SAMPLES)

    def test_waiting_list_requests_can_be_notified(self):
        day = local_iso(19, 0, 5)[:10]
        created = self.call('waitlist', {'restaurant_id': 1, 'date': day, 'from_min': 1140, 'to_min': 1230,
                                         'party_size': 2, 'note': 'Corner table'}, user=self.customer)
        mine = [r for r in self.call('waitlist', user=self.manager)['requests'] if r['id'] == created['id']]
        self.assertEqual([r['guest'] for r in mine], ['Alex Chen'])
        self.assertEqual(mine[0]['status'], 'active')
        self.call('waitlist/%d/notify' % created['id'], method='POST', user=self.manager)
        after = [r for r in self.call('waitlist', user=self.manager)['requests'] if r['id'] == created['id']][0]
        self.assertEqual(after['status'], 'notified')
        self.expect(409, self.call, 'waitlist/%d/notify' % created['id'], method='POST', user=self.manager)

    def test_closed_weekday_offers_no_slots(self):
        monday = next_local(0, restaurant=3)
        view = self.call('restaurants/3', {'date': monday.isoformat()}, self.customer, method='GET')
        self.assertEqual(view['slots'], [])
        self.assertEqual([p for p in view['service_periods'] if p['weekday'] == 0], [], 'Sora Dining is closed on Mondays')


class ConfirmationTests(ApiCase):
    def test_flagged_booking_can_be_confirmed_and_leaves_the_to_do_list(self):
        table = self.own_table('T90')
        rid = self.book(table=table, hour=19, days=0, duration=60)
        tasks = [a for a in self.call('actions', user=self.manager)['actions'] if a['kind'] == 'flagged']
        self.assertTrue(tasks, 'the recurring no-show guest must raise a confirmation task')
        # The task for this booking, whatever else the day holds.
        task = [a for a in tasks if a['reservation_id'] == rid][0]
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
        table = self.own_table('T90')
        future = self.book(table=table, hour=19, days=2, duration=60)
        self.expect(403, self.call, 'reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.customer)
        self.expect(403, self.call, 'reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.other_manager)
        self.call('reservations/%d' % future, {'confirmed': True}, method='PATCH', user=self.manager)

        # A sitting that is already on the floor cannot be confirmed any more.
        started = self.unresolved_booking(table=table)
        self.expect(409, self.call, 'reservations/%d' % started, {'confirmed': True}, method='PATCH', user=self.manager)

    def test_cancelled_bookings_are_folded_into_the_same_list(self):
        table = self.own_table('T90')
        rid = self.book(table=table, hour=19, days=0, duration=90)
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
