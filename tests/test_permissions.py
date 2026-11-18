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
        # Alex Chen no-shows twice at Ember Kitchen; Jade & Juniper's manager must not see it.
        for days in (5, 6):
            start = local_iso(20, 0, days, restaurant=2)
            end = local_iso(21, 30, days, restaurant=2)
            rid = self.insert("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status) "
                    "VALUES(1,7,(SELECT restaurant_id FROM dining_tables WHERE id=7),?,?,2,'booked')", (start, end))
            self.insert("INSERT INTO attendance_records VALUES(?, 'no_show', 5, ?)", (rid, start))
            self.insert("UPDATE reservations SET status='no_show' WHERE id=?", (rid,))
        at_home = [r for r in self.call('reservations', user=self.manager)['reservations'] if r['guest']['name'] == 'Alex Chen']
        self.assertTrue(at_home)
        for row in at_home:
            self.assertEqual(row['guest']['samples'], 4, 'samples must count this venue only')
            self.assertEqual(row['guest']['no_shows'], 2)
        elsewhere = [r for r in self.call('reservations', user=self.other_manager)['reservations'] if r['guest']['name'] == 'Alex Chen']
        self.assertTrue(elsewhere)
        self.assertEqual({(r['guest']['samples'], r['guest']['no_shows']) for r in elsewhere}, {(2, 2)})


if __name__ == '__main__':
    unittest.main()
