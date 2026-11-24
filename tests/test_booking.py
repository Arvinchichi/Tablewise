"""Booking lifecycle from the diner's point of view: create, conflict, cancel, move."""
import concurrent.futures
import sqlite3
import unittest

from support import ApiCase, local_iso


class BookingTests(ApiCase):
    def test_books_a_table_inside_service_hours(self):
        rid = self.book(hour=12, duration=60)
        row = self.call('reservations/%d' % rid)['reservation']
        self.assertEqual((row['status'], row['label'], row['party_size']), ('booked', 'T02', 2))
        self.assertEqual(row['guest']['name'], 'Alex Chen')

    def test_rejects_a_time_when_the_kitchen_is_closed(self):
        start = local_iso(3, 0, 3)
        self.expect(409, self.call, 'reservations', {'table_id': 2, 'start_at': start, 'party_size': 2, 'duration': 90})
        availability = self.call('availability', {'restaurant_id': 1, 'start_at': start, 'party_size': 2, 'duration': 90})
        self.assertFalse(availability['open'])
        self.assertTrue(availability['next_slots'], 'a closed slot must suggest the next open one')

    def test_same_table_cannot_be_double_booked_but_adjacent_is_fine(self):
        self.book(hour=12, duration=60)
        self.expect(409, self.book, hour=12, duration=60)
        self.book(hour=13, duration=60)  # starts exactly when the first ends

    def test_party_larger_than_the_table_is_refused(self):
        self.expect(409, self.book, table=2, party=4, duration=60)

    def test_cancelling_frees_the_slot_again(self):
        rid = self.book(hour=12, duration=60)
        self.call('status', {'id': rid, 'status': 'cancelled'})
        self.book(hour=12, duration=60)

    def test_only_one_of_several_parallel_bookings_wins(self):
        def attempt(_):
            try:
                self.book(hour=12, duration=60)
                return True
            except Exception:
                return False

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            wins = list(pool.map(attempt, range(8)))
        self.assertEqual(sum(wins), 1)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM reservations WHERE table_id=2 AND start_at=?', (local_iso(12, 0, 3),)), 1)

    def test_past_start_is_refused(self):
        self.expect(400, self.call, 'reservations', {'table_id': 2, 'start_at': local_iso(12, 0, -1), 'party_size': 2, 'duration': 60})

    def test_reschedule_moves_a_booking_and_keeps_the_conflict_rule(self):
        rid = self.book(table=2, hour=12, duration=60)
        moved = local_iso(13, 0, 3)
        self.call('reservations/%d/reschedule' % rid, {'start_at': moved, 'duration': 60}, method='POST')
        self.assertEqual(self.call('reservations/%d' % rid)['reservation']['start_at'], moved)
        blocker = self.book(table=2, hour=12, duration=60)
        self.expect(409, self.call, 'reservations/%d/reschedule' % rid, {'start_at': local_iso(12, 0, 3), 'duration': 60}, method='POST')
        self.assertNotEqual(blocker, rid)

    def test_diner_can_attach_a_note_to_their_booking(self):
        rid = self.book(hour=12, duration=60)
        self.call('reservations/%d' % rid, {'note': '  high chair for a toddler '}, method='PATCH')
        self.assertEqual(self.call('reservations/%d' % rid)['reservation']['note'], 'high chair for a toddler')

    def test_waiting_list_never_holds_the_table(self):
        query = {'restaurant_id': 1, 'start_at': local_iso(19, 0, 3), 'party_size': 2, 'duration': 60}
        before = {t['label'] for t in self.call('availability', query)['tables']}
        request = self.call('waitlist', {'restaurant_id': 1, 'date': local_iso(19, 0, 3)[:10],
                                         'from_min': 1140, 'to_min': 1200, 'party_size': 2})
        after = {t['label'] for t in self.call('availability', query)['tables']}
        self.assertEqual(after, before, 'a waiting-list request must not remove a table from availability')
        listed = [r for r in self.call('waitlist', user=self.manager)['requests'] if r['id'] == request['id']]
        self.assertTrue(listed, 'the request has to reach the waiting list it is for')
        self.assertEqual(listed[0]['guest'], 'Alex Chen')
        self.assertEqual((listed[0]['from_min'], listed[0]['to_min'], listed[0]['status']), (1140, 1200, 'active'))

    def test_a_sitting_must_finish_before_the_kitchen_closes(self):
        # Lunch closes at 14:30 and a 120-minute sitting from 13:00 would run to 15:00.
        self.expect(409, self.call, 'reservations', {'table_id': 2, 'start_at': local_iso(13, 0, 3), 'party_size': 2, 'duration': 120})

    def test_reschedule_cannot_leave_service_hours(self):
        rid = self.book(table=2, hour=12, duration=60)
        self.expect(409, self.call, 'reservations/%d/reschedule' % rid, {'start_at': local_iso(3, 0, 3), 'duration': 60}, method='POST')

    def test_outside_hours_cannot_be_written_even_with_direct_sql(self):
        night = local_iso(3, 0, 3)
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                        'VALUES(3,2,(SELECT restaurant_id FROM dining_tables WHERE id=2),?,?,2)',
                        (night, local_iso(4, 30, 3)))


if __name__ == '__main__':
    unittest.main()
