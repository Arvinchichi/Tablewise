"""Role and venue isolation: what a manager or diner may see and touch."""
import unittest

from support import ApiCase, local_iso


class PermissionTests(ApiCase):
    def test_manager_sees_only_their_own_venue(self):
        listed = self.call('restaurants', user=self.manager)['restaurants']
        self.assertEqual([r['id'] for r in listed], [1])
        self.assertEqual(listed[0]['managers'], ['Jamie Wong', 'Robin Chan'])
        self.assertEqual([r['id'] for r in self.call('restaurants', user=self.other_manager)['restaurants']], [2])
        self.assertEqual(len(self.call('restaurants', user=self.customer)['restaurants']), 3)
        self.assertNotIn('managers', self.call('restaurants', user=self.customer)['restaurants'][0])
        self.expect(403, self.call, 'restaurants/2', user=self.manager)

    def test_manager_cannot_touch_another_venue(self):
        foreign = self.call('reservations', {'table_id': 9, 'start_at': local_iso(20, 0, 4), 'party_size': 2, 'duration': 90}, self.other_customer)['id']
        self.expect(403, self.call, 'status', {'id': foreign, 'status': 'cancelled'}, self.manager)
        self.expect(403, self.call, 'reservations/%d/reschedule' % foreign, {'start_at': local_iso(20, 0, 5), 'duration': 90}, self.manager)
        self.expect(403, self.call, 'tables/7', {'capacity': 2}, method='PATCH', user=self.manager)
        self.assertEqual([t['label'] for t in self.call('timeline', user=self.other_manager)['tables']], ['T01', 'T02', 'T03', 'T04', 'T05', 'T06'])

    def test_co_managers_share_one_ledger(self):
        rid = self.book(hour=13, duration=60)
        mine = {r['id'] for r in self.call('reservations', user=self.manager)['reservations']}
        theirs = {r['id'] for r in self.call('reservations', user=self.co_manager)['reservations']}
        self.assertIn(rid, mine)
        self.assertEqual(mine, theirs)
        self.call('status', {'id': rid, 'status': 'cancelled'}, self.co_manager)
        self.assertEqual(self.call('reservations/%d' % rid)['reservation']['status'], 'cancelled')

    def test_diner_sees_only_their_own_bookings(self):
        rid = self.book(hour=13, duration=60)
        self.assertIn(rid, {r['id'] for r in self.call('reservations')['reservations']})
        self.assertNotIn(rid, {r['id'] for r in self.call('reservations', user=self.other_customer)['reservations']})
        self.expect(403, self.call, 'reservations/%d' % rid, user=self.other_customer)

    def test_guest_history_never_crosses_venues(self):
        """A diner's record at one restaurant must not be inferable from another venue's ledger."""
        # Ada visits both venues: one no-show at Jade & Juniper, two at Ember Kitchen.
        guest = self.own_customer('Ada Cross', outcomes=('no_show',), restaurant=1)
        ember_table = self.own_table(capacity=4, restaurant=2)
        self.record_outcome(guest['id'], ember_table, days=-6, outcome='no_show', restaurant=2)
        self.record_outcome(guest['id'], ember_table, days=-5, outcome='no_show', restaurant=2)
        self.refresh_risk(guest['id'])
        at_home = [r for r in self.call('reservations', {'limit': 500}, self.manager, method='GET')['reservations']
                   if r['guest']['name'] == 'Ada Cross']
        self.assertTrue(at_home)
        self.assertEqual({(r['guest']['samples'], r['guest']['no_shows']) for r in at_home}, {(1, 1)},
                         'samples must count this venue only')
        elsewhere = [r for r in self.call('reservations', {'limit': 500}, self.other_manager, method='GET')['reservations']
                     if r['guest']['name'] == 'Ada Cross']
        self.assertTrue(elsewhere)
        self.assertEqual({(r['guest']['samples'], r['guest']['no_shows']) for r in elsewhere}, {(2, 2)})


if __name__ == '__main__':
    unittest.main()
