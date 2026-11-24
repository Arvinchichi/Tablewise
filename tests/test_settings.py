"""Venue settings a manager owns: service hours, sitting lengths, the booking grid."""
import datetime as dt
import unittest

from support import ApiCase, local_iso


class ServiceHourTests(ApiCase):
    def test_manager_can_add_move_and_remove_a_period(self):
        created = self.call('service-periods', {'weekday': 6, 'label': 'Late', 'open_min': 1320, 'close_min': 1410}, self.manager)
        period = [p for p in self.periods(6) if p['label'] == 'Late'][0]
        self.assertEqual((period['open_min'], period['close_min']), (1320, 1410))
        self.assertEqual(len(created['service_periods']), 15, 'seven days, two sittings, plus the new one')

        self.call('service-periods/%d' % period['id'], {'close_min': 1440}, method='PATCH', user=self.manager)
        self.assertEqual([p['close_min'] for p in self.periods(6) if p['label'] == 'Late'], [1440])

        self.call('service-periods/%d' % period['id'], method='DELETE', user=self.manager)
        self.assertNotIn('Late', [p['label'] for p in self.periods(6)])

    def test_hours_must_be_sane_and_must_not_overlap(self):
        self.expect(409, self.call, 'service-periods', {'weekday': 0, 'label': 'Brunch', 'open_min': 780, 'close_min': 900}, self.manager)
        self.expect(400, self.call, 'service-periods', {'weekday': 0, 'label': 'Backwards', 'open_min': 900, 'close_min': 780}, self.manager)
        self.expect(400, self.call, 'service-periods', {'weekday': 9, 'label': 'Nowhere', 'open_min': 600, 'close_min': 700}, self.manager)
        self.expect(409, self.call, 'service-periods', {'weekday': 0, 'label': 'Lunch', 'open_min': 600, 'close_min': 700}, self.manager)

    def test_hours_cannot_be_shortened_out_from_under_a_booking(self):
        day = dt.date.fromisoformat(local_iso(12, 0, 1)[:10])
        self.book(table=self.own_table('T90'), hour=12, days=1, duration=60)
        lunch = [p for p in self.periods(day.weekday()) if p['label'] == 'Lunch'][0]
        self.expect(409, self.call, 'service-periods/%d' % lunch['id'], {'close_min': 700}, method='PATCH', user=self.manager)

    def test_a_whole_day_cannot_be_closed_out_from_under_a_booking(self):
        day = dt.date.fromisoformat(local_iso(19, 0, 2)[:10])
        self.book(table=self.own_table('T90'), hour=19, days=2, duration=90)
        dinner = [p for p in self.periods(day.weekday()) if p['label'] == 'Dinner'][0]
        self.expect(409, self.call, 'service-periods/%d' % dinner['id'], method='DELETE', user=self.manager)

    def test_only_the_assigned_venue_can_be_edited(self):
        lunch = [p for p in self.periods(0) if p['label'] == 'Lunch'][0]
        self.expect(403, self.call, 'service-periods/%d' % lunch['id'], {'open_min': 660}, method='PATCH', user=self.other_manager)
        self.expect(403, self.call, 'service-periods/%d' % lunch['id'], method='DELETE', user=self.other_manager)
        self.expect(403, self.call, 'service-periods', {'weekday': 0, 'label': 'X', 'open_min': 600, 'close_min': 700}, user=self.customer)
        before = self.periods(0)
        self.call('service-periods', {'weekday': 0, 'label': 'Extra', 'open_min': 600, 'close_min': 650}, user=self.other_manager)
        self.assertEqual(self.periods(0), before, 'another venue\u2019s hours must not move')


class BookingRuleTests(ApiCase):
    def test_rules_are_visible_and_editable(self):
        dash = self.call('dashboard', user=self.manager)
        self.assertEqual(dash['durations'], [60, 90, 120])
        self.assertEqual(dash['restaurant']['slot_interval_min'], 30)
        self.assertEqual(len(dash['service_periods']), len({(p['weekday'], p['label']) for p in dash['service_periods']}))
        self.assertGreaterEqual(len(dash['service_periods']), 12)

        self.call('settings', {'slot_interval_min': 60, 'durations': [60, 120]}, method='PATCH', user=self.manager)
        fresh = self.call('dashboard', user=self.manager)
        self.assertEqual((fresh['restaurant']['slot_interval_min'], fresh['durations']), (60, [60, 120]))

    def test_bad_rules_are_refused(self):
        self.expect(400, self.call, 'settings', {'slot_interval_min': 5}, method='PATCH', user=self.manager)
        self.expect(400, self.call, 'settings', {'durations': []}, method='PATCH', user=self.manager)
        self.expect(400, self.call, 'settings', {'durations': [45]}, method='PATCH', user=self.manager)
        self.expect(403, self.call, 'settings', {'slot_interval_min': 60}, method='PATCH', user=self.customer)
        # Another venue's manager may edit their own rules, but not this venue's.
        self.call('settings', {'slot_interval_min': 60}, method='PATCH', user=self.other_manager)
        self.assertEqual(self.call('dashboard', user=self.manager)['restaurant']['slot_interval_min'], 30)

    def test_the_grid_and_the_sittings_reach_the_diner(self):
        day = local_iso(18, 0, 3)[:10]
        self.call('settings', {'slot_interval_min': 30}, method='PATCH', user=self.manager)
        fine = self.call('restaurants/1', {'date': day, 'party_size': 2, 'duration': 60, 'slot_limit': 24}, method='GET')
        self.call('settings', {'slot_interval_min': 60}, method='PATCH', user=self.manager)
        coarse = self.call('restaurants/1', {'date': day, 'party_size': 2, 'duration': 60, 'slot_limit': 24}, method='GET')
        self.assertTrue(coarse['slots'])
        self.assertLess(len(coarse['slots']), len(fine['slots']), 'a 60-minute grid offers fewer starts than a 30-minute one')
        self.assertTrue({slot['label'] for slot in coarse['slots']} <= {slot['label'] for slot in fine['slots']})

    def test_a_sitting_the_venue_does_not_offer_is_refused(self):
        day = local_iso(18, 0, 3)[:10]
        self.call('settings', {'durations': [60, 120]}, method='PATCH', user=self.manager)
        self.expect(400, self.call, 'restaurants/1', {'date': day, 'duration': 90}, method='GET')
        self.expect(400, self.call, 'reservations', {'table_id': 2, 'start_at': local_iso(12, 0, 4), 'party_size': 2, 'duration': 90})

    def test_hours_and_rules_change_what_the_venue_page_offers(self):
        # Five days out: far enough that no seeded booking sits on that weekday.
        day = dt.date.fromisoformat(local_iso(18, 0, 5)[:10])
        # Close the day: remove both seeded periods.
        for period in self.periods(day.weekday()):
            self.call('service-periods/%d' % period['id'], method='DELETE', user=self.manager)
        page = self.call('restaurants/1', {'date': day.isoformat(), 'party_size': 2}, method='GET')
        self.assertEqual(page['slots'], [])
        self.assertEqual([p for p in page['service_periods'] if p['weekday'] == day.weekday()], [])
        self.call('service-periods', {'weekday': day.weekday(), 'label': 'One sitting', 'open_min': 1080, 'close_min': 1200}, self.manager)
        again = self.call('restaurants/1', {'date': day.isoformat(), 'party_size': 2}, method='GET')
        self.assertTrue(again['slots'])
        self.assertTrue(all(18 <= int(slot['label'][:2]) < 20 for slot in again['slots']))


if __name__ == '__main__':
    unittest.main()
