"""What a diner can discover and see about their own bookings."""
import unittest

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

    def test_availability_summary_can_be_filtered_by_service(self):
        day = local_iso(18, 0, 3)[:10]
        summary = self.call('availability/summary', {'date': day, 'party_size': 2, 'period': 'Dinner'}, method='GET')
        self.assertEqual(summary['period'], 'Dinner')
        self.assertTrue(all(int(row['next_label'][:2]) >= 17 for row in summary['restaurants']))

    def test_a_booking_row_identifies_its_venue(self):
        rid = self.book(hour=12, duration=60)
        row = self.call('reservations/%d' % rid)['reservation']
        self.assertEqual(row['restaurant_id'], 1)

    def test_diner_cannot_open_the_manager_workspace(self):
        for path in ('dashboard', 'actions', 'timeline', 'waitlist'):
            self.expect(403, self.call, path, user=self.customer)
        self.expect(403, self.call, 'tables', {'label': 'T99', 'capacity': 4}, user=self.customer)
        self.expect(403, self.call, 'reservations', {'table_id': 2, 'start_at': local_iso(12, 0, 4), 'party_size': 2, 'duration': 60}, user=self.manager)


if __name__ == '__main__':
    unittest.main()
