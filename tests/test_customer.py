"""What a diner can discover and see about their own bookings."""
import datetime as dt
import unittest

import app
from support import ApiCase, local_iso


class CustomerTests(ApiCase):
    def test_search_returns_venues_with_contact_details(self):
        venues = self.call('restaurants', {'q': 'jade'}, method='GET')['restaurants']
        self.assertEqual([v['name'] for v in venues], ['Jade & Juniper'])
        venue = venues[0]
        self.assertEqual(venue['address'], "12 Queen's Road Central")
        self.assertEqual(venue['price_level'], '$$$')
        self.assertTrue(venue['phone'])

    def test_venue_page_lists_hours_and_bookable_slots(self):
        page = self.call('restaurants/1', {'date': local_iso(18, 0, 3)[:10], 'party_size': 2}, method='GET')
        self.assertEqual({p['label'] for p in page['service_periods']}, {'Lunch', 'Dinner'})
        self.assertTrue(page['slots'], 'an open day must offer slots')
        self.assertRegex(page['slots'][0]['label'], r'^\d\d:\d\d$')

    def test_availability_summary_is_per_party_size(self):
        day = local_iso(19, 0, 3)[:10]
        small = self.call('availability/summary', {'date': day, 'party_size': 2}, method='GET')['restaurants']
        big = self.call('availability/summary', {'date': day, 'party_size': 12}, method='GET')['restaurants']
        self.assertEqual([r['id'] for r in small], [1, 2, 3])
        self.assertTrue(all(r['status'] == 'available' and r['next_slot'] for r in small))
        # The largest table in the demo seats eight, so a party of twelve cannot be
        # seated anywhere: the summary has to say so rather than quote a time.
        self.assertEqual([r['status'] for r in big], ['full', 'full', 'full'])
        self.assertTrue(all(r['next_slot'] is None and r['next_label'] is None for r in big))

    def test_own_records_match_my_history(self):
        # A diner with exactly three visits, so the rule is the only thing deciding.
        guest = self.own_customer('Nia History', outcomes=('attended', 'attended', 'no_show'))
        records = self.call('me/records', user=guest, method='GET')
        self.assertEqual((records['completed'], records['no_shows'], records['flagged']), (3, 1, True),
                         'one no-show in three visits is over the rule')
        self.assertEqual(len(records['history']), 3)
        self.assertEqual({row['status'] for row in records['history']}, {'attended', 'no_show'})
        self.assertEqual(records['rule']['min_samples'], app.NO_SHOW_MIN_SAMPLES)
        empty = self.call('me/records', user=self.own_customer('Rae Empty'), method='GET')
        self.assertEqual((empty['completed'], empty['flagged'], empty['venues'], empty['history']),
                         (0, False, [], []), 'a guest with no visits has nothing to quote')

    def test_records_are_broken_down_the_same_way_a_manager_sees_them(self):
        guest = self.own_customer('Nia Ledger', outcomes=('attended', 'no_show', 'attended'))
        records = self.call('me/records', user=guest, method='GET')
        self.assertEqual([(v['name'], v['completed'], v['no_shows']) for v in records['venues']],
                         [('Jade & Juniper', 3, 1)])
        ledger = self.call('reservations', {'limit': 500}, self.manager, method='GET')['reservations']
        quoted = {(row['guest']['samples'], row['guest']['no_shows'])
                  for row in ledger if row['guest']['name'] == 'Nia Ledger'}
        self.assertEqual(quoted, {(3, 1)}, 'the venue must quote the same window the diner is shown')

    def test_slots_can_be_limited_and_filtered_by_service(self):
        day = local_iso(18, 0, 3)[:10]
        more = self.call('restaurants/1', {'date': day, 'party_size': 2, 'slot_limit': 6}, method='GET')
        self.assertEqual(len(more['slots']), 6)
        dinner = self.call('restaurants/1', {'date': day, 'party_size': 2, 'period': 'Dinner'}, method='GET')
        self.assertTrue(dinner['slots'])
        self.assertTrue(all(int(slot['label'][:2]) >= 17 for slot in dinner['slots']))

    def test_venue_page_returns_the_whole_timetable(self):
        day = local_iso(18, 0, 3)[:10]
        page = self.call('restaurants/1', {'date': day, 'party_size': 2, 'slot_limit': 6}, method='GET')
        grid = page['grid']
        self.assertTrue(grid, 'a service day must expose its whole grid')
        self.assertEqual({slot['meal'] for slot in grid}, {'Lunch', 'Dinner'})
        self.assertTrue(all(slot['status'] in ('open', 'full', 'past') for slot in grid))
        self.assertEqual([slot['start_at'] for slot in page['slots']],
                         [slot['start_at'] for slot in grid if slot['status'] == 'open'][:6],
                         'slots stays the bookable shortlist, still capped by slot_limit')
        self.assertGreater(len(grid), len(page['slots']),
                           'the diner page must see times past the six-slot shortlist')

    def test_past_times_stay_in_the_grid_but_never_in_the_shortlist(self):
        today = local_iso(12, 40, 0)[:10]
        page = self.call('restaurants/1', {'date': today, 'party_size': 2}, method='GET')
        self.assertTrue(any(slot['status'] == 'past' for slot in page['grid']),
                        'the frozen clock is 12:40, so lunch starts must be past')
        self.assertTrue(all(slot['status'] != 'past' for slot in page['slots']))
        # The one-line summary on the discover page follows the same rule.
        summary = self.call('availability/summary', {'party_size': 2}, method='GET')['restaurants']
        for row in summary:
            if row['next_slot']:
                self.assertGreater(row['next_label'], '12:40',
                                   'a summary must not offer a time that has already gone')

    def test_a_booked_out_time_is_marked_full_and_left_out_of_the_shortlist(self):
        day = local_iso(19, 0, 4)[:10]
        for table in (1, 2, 3, 4, 5, 6):
            self.book(table=table, hour=19, days=4, duration=60)
        page = self.call('restaurants/1', {'date': day, 'party_size': 2, 'duration': 60, 'slot_limit': 24},
                         method='GET')
        states = {slot['label']: slot['status'] for slot in page['grid']}
        self.assertEqual(states.get('19:00'), 'full', 'every table is taken at seven')
        self.assertNotIn('19:00', [slot['label'] for slot in page['slots']])
        self.assertIn('20:00', [slot['label'] for slot in page['slots']], 'the sitting after is still free')

    def test_availability_summary_can_be_filtered_by_service(self):
        day = local_iso(18, 0, 3)[:10]
        summary = self.call('availability/summary', {'date': day, 'party_size': 2, 'period': 'Dinner'}, method='GET')
        self.assertEqual(summary['period'], 'Dinner')
        self.assertTrue(all(int(row['next_label'][:2]) >= 17 for row in summary['restaurants']))

    def test_a_booking_row_identifies_its_venue(self):
        rid = self.book(hour=12, duration=60)
        row = self.call('reservations/%d' % rid)['reservation']
        self.assertEqual(row['restaurant_id'], 1)

    def test_my_bookings_filter_by_date_and_restaurant(self):
        # A guest nothing else touches, so every total below is this test's own.
        guest = self.own_customer('Nia Fresh')
        table = self.own_table('T90')
        today = local_iso(12, 0, 0)[:10]
        tomorrow = local_iso(12, 0, 1)[:10]
        tonight = self.book(table=table, hour=19, days=0, duration=90, user=guest)
        tomorrow_night = self.book(table=table, hour=19, days=1, duration=90, user=guest)
        today_rows = self.call('reservations', {'date': today}, user=guest, method='GET')
        self.assertEqual([row['id'] for row in today_rows['reservations']], [tonight])
        self.assertEqual(today_rows['reservations'][0]['restaurant'], 'Jade & Juniper')
        tomorrow_rows = self.call('reservations', {'date': tomorrow}, user=guest, method='GET')
        self.assertEqual([row['id'] for row in tomorrow_rows['reservations']], [tomorrow_night])
        self.assertTrue(all(app.to_local(row['start_at'], 480).date().isoformat() == tomorrow
                            for row in tomorrow_rows['reservations']),
                        'the date filter must use the venue clock')
        jade = self.call('reservations', {'q': 'jade'}, user=guest, method='GET')
        self.assertEqual(jade['total'], 2)
        self.assertEqual({row['restaurant'] for row in jade['reservations']}, {'Jade & Juniper'})
        self.assertEqual(self.call('reservations', {'q': 'central'}, user=guest, method='GET')['total'], 2,
                         'search covers the area as well as the name')
        self.assertEqual(self.call('reservations', {'q': 'ember'}, user=guest, method='GET')['total'], 0,
                         'another restaurant must not leak into the search')
        combo = self.call('reservations', {'date': tomorrow, 'q': 'jade'}, user=guest, method='GET')
        self.assertEqual(combo['total'], 1)
        self.expect(400, self.call, 'reservations', {'date': 'not-a-date'}, user=guest, method='GET')

    def test_diner_cannot_open_the_manager_workspace(self):
        for path in ('dashboard', 'actions', 'timeline', 'waitlist'):
            self.expect(403, self.call, path, user=self.customer)
        self.expect(403, self.call, 'tables', {'label': 'T99', 'capacity': 4}, user=self.customer)
        self.expect(403, self.call, 'reservations', {'table_id': 2, 'start_at': local_iso(12, 0, 4), 'party_size': 2, 'duration': 60}, user=self.manager)


    def test_venue_page_offers_the_sitting_lengths_the_manager_set(self):
        day = local_iso(18, 0, 3)[:10]
        page = self.call('restaurants/1', {'date': day, 'party_size': 2}, method='GET')
        self.assertEqual(page['durations'], [60, 90, 120])
        self.assertEqual(page['duration'], 90, 'the default sitting is the middle one')
        short = self.call('restaurants/1', {'date': day, 'party_size': 2, 'duration': 60, 'slot_limit': 24}, method='GET')
        long = self.call('restaurants/1', {'date': day, 'party_size': 2, 'duration': 120, 'slot_limit': 24}, method='GET')

        def last_start(data):
            return max(int(slot['label'][:2]) * 60 + int(slot['label'][3:]) for slot in data['slots'])

        self.assertLess(last_start(long), last_start(short), 'a longer sitting has to start earlier')
        self.expect(400, self.call, 'restaurants/1', {'date': day, 'duration': 45}, method='GET')

    def test_the_chosen_sitting_is_what_gets_booked(self):
        page = self.call('restaurants/1', {'date': local_iso(18, 0, 3)[:10], 'party_size': 2, 'duration': 60}, method='GET')
        start = page['slots'][0]['start_at']
        rid = self.call('reservations', {'table_id': 2, 'start_at': start, 'party_size': 2, 'duration': 60})['id']
        row = self.call('reservations/%d' % rid)['reservation']
        self.assertEqual(row['start_at'], start)
        self.assertEqual((dt.datetime.fromisoformat(row['end_at']) - dt.datetime.fromisoformat(row['start_at'])).total_seconds(), 3600)
        self.expect(400, self.call, 'reservations', {'table_id': 3, 'start_at': start, 'party_size': 2, 'duration': 45})

    def test_availability_respects_the_chosen_sitting(self):
        start = local_iso(19, 0, 3)
        self.assertTrue(self.call('availability', {'restaurant_id': 1, 'start_at': start, 'party_size': 2, 'duration': 120})['open'])
        late = self.call('availability', {'restaurant_id': 1, 'start_at': local_iso(21, 0, 3), 'party_size': 2, 'duration': 120})
        self.assertFalse(late['open'], 'a 120-minute sitting at 21:00 would run past closing')
        self.assertTrue(late['next_slots'])


class VenueClockTests(ApiCase):
    """A venue keeps its own clock: the ledger's date filter follows it, not UTC."""

    def test_the_date_filter_uses_the_venue_clock(self):
        ember = {'id': 5, 'role': 'manager', 'restaurant_id': 2}
        # A dining room on UTC-5: its 19:00 sitting starts at 00:00 the next day in
        # UTC. Both demo timestamps land on the same date only because every seeded
        # venue runs on Hong Kong time, so the difference has to be manufactured.
        self.insert('UPDATE restaurants SET utc_offset_min=? WHERE id=?', (-300, 2))
        db = app.connect()
        try:
            venue_day = app.local_today(db, 1) + dt.timedelta(days=4)
        finally:
            db.close()
        start = app.to_utc(dt.datetime.combine(venue_day, dt.time(19, 0)), -300)
        rid = self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                          'VALUES(3,7,2,?,?,2)',
                          (start.isoformat(timespec='minutes'),
                           (start + dt.timedelta(minutes=60)).isoformat(timespec='minutes')))
        self.assertEqual(start.date(), venue_day + dt.timedelta(days=1),
                         'the stored timestamp already belongs to the next UTC day')
        own_day = self.call('reservations', {'date': venue_day.isoformat()}, ember, method='GET')
        self.assertIn(rid, [row['id'] for row in own_day['reservations']],
                      'the booking belongs to the venue day')
        utc_day = self.call('reservations', {'date': start.date().isoformat()}, ember, method='GET')
        self.assertNotIn(rid, [row['id'] for row in utc_day['reservations']],
                         'the UTC day is not the venue day')


if __name__ == '__main__':
    unittest.main()
