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
        big = self.call('availability/summary', {'date': day, 'party_size': 8}, method='GET')['restaurants']
        self.assertEqual([r['id'] for r in small], [1, 2, 3])
        self.assertTrue(all(r['status'] == 'available' and r['next_slot'] for r in small))
        self.assertRegex(big[0]['next_label'], r'^\d\d:\d\d$')

    def test_own_records_match_my_history(self):
        records = self.call('me/records', method='GET')
        self.assertEqual((records['completed'], records['no_shows'], records['flagged']), (4, 2, True))
        self.assertEqual(len(records['history']), 4)
        self.assertEqual(records['rule']['min_samples'], 3)
        empty = self.call('me/records', user=self.other_customer, method='GET')
        self.assertEqual((empty['completed'], empty['flagged']), (0, False))

    def test_records_are_broken_down_the_same_way_a_manager_sees_them(self):
        records = self.call('me/records', method='GET')
        self.assertEqual([(v['name'], v['completed'], v['no_shows']) for v in records['venues']],
                         [('Jade & Juniper', 4, 2)])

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
        today = local_iso(12, 0, 0)[:10]
        tomorrow = local_iso(12, 0, 1)[:10]
        today_rows = self.call('reservations', {'date': today}, method='GET')
        self.assertEqual(today_rows['total'], 1)
        self.assertEqual(today_rows['reservations'][0]['restaurant'], 'Jade & Juniper')
        tomorrow_rows = self.call('reservations', {'date': tomorrow}, method='GET')
        self.assertEqual(tomorrow_rows['total'], 1)
        self.assertTrue(all(app.to_local(row['start_at'], 480).date().isoformat() == tomorrow
                            for row in tomorrow_rows['reservations']),
                        'the date filter must use the venue clock')
        jade = self.call('reservations', {'q': 'jade'}, method='GET')
        self.assertEqual(jade['total'], 7)
        self.assertEqual({row['restaurant'] for row in jade['reservations']}, {'Jade & Juniper'})
        self.assertEqual(self.call('reservations', {'q': 'central'}, method='GET')['total'], 7,
                         'search covers the area as well as the name')
        self.assertEqual(self.call('reservations', {'q': 'ember'}, method='GET')['total'], 0,
                         'another customer\u2019s booking must not leak into the search')
        combo = self.call('reservations', {'date': tomorrow, 'q': 'jade'}, method='GET')
        self.assertEqual(combo['total'], 1)
        self.expect(400, self.call, 'reservations', {'date': 'not-a-date'}, method='GET')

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


if __name__ == '__main__':
    unittest.main()
