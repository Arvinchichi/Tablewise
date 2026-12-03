"""The two seed profiles: what a visitor sees, and what the tests drive.

`--init` builds `demo`: three venues with their own configuration, a year of
trade, the edge cases the walkthrough needs, and two sold-out sessions. That is
what a visitor opens, so its shape is a promise worth locking.

`--profile story` builds only the nine scripted rows - one per edge case - on a
floor quiet enough for a test to stage its own scene. The API suite seeds that
one, so these two tests are what keep the two profiles from drifting.
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

import app
from support import frozen_now


class SeedCase(unittest.TestCase):
    profile = 'demo'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app.DB = str(Path(self._tmp.name) / (self.profile + '.db'))
        app.SESSIONS.clear()
        app.now = lambda: frozen_now(12, 40)
        app.init_db(self.profile)
        self.db = app.connect()
        self.manager = {'id': 2, 'role': 'manager', 'restaurant_id': 1}
        self.customer = {'id': 1, 'role': 'customer', 'restaurant_id': None}

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def scalar(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()[0]

    def call(self, path, data=None, user=None):
        return app.dispatch('/api/' + path, 'GET', data or {}, user or self.manager, self.db)


class DemoSeedTests(SeedCase):
    """The default profile: dense enough for every screen, still deterministic."""

    def test_the_default_profile_is_a_year_of_business(self):
        self.assertGreaterEqual(self.scalar('SELECT COUNT(*) FROM reservations'), 3000)
        self.assertGreaterEqual(self.scalar("SELECT COUNT(*) FROM reservations WHERE status='booked'"), 25)
        for status in ('attended', 'no_show', 'cancelled'):
            self.assertGreater(self.scalar('SELECT COUNT(*) FROM reservations WHERE status=?', (status,)), 0,
                               'the demo has to show ' + status + ' rows, not describe them')
        # Every venue keeps books, not only the two the walkthrough walks through.
        self.assertEqual({row[0] for row in self.db.execute('SELECT DISTINCT restaurant_id FROM reservations')},
                         {1, 2, 3})

    def test_daily_volume_follows_a_weekday_curve(self):
        per_day = dict(self.db.execute(
            "SELECT date(start_at,'+480 minutes') d, COUNT(*) FROM reservations "
            "WHERE restaurant_id=1 AND date(start_at,'+480 minutes') < date('now','+480 minutes') "
            "GROUP BY d").fetchall())
        volumes = sorted(per_day.values())
        self.assertGreaterEqual(volumes[-1] - volumes[0], 4,
                                'a flat line is not a business: weekends must be busier than Mondays')

    def test_every_party_size_band_has_bookings(self):
        bands = self.call('insights', {'days': 30})['party_bands']
        self.assertTrue(all(band['bookings'] for band in bands), bands)

    def test_trend_covers_most_of_the_month(self):
        series = self.call('insights', {'days': 30})['series']
        self.assertEqual(len(series), 30)
        self.assertGreaterEqual(sum(1 for day in series if day['bookings']), 25,
                                'the 30-day chart cannot have gaps in a venue that trades every day')

    def test_sources_and_confirmations_have_variety(self):
        sources = {row['source'] for row in self.db.execute('SELECT DISTINCT source FROM reservations')}
        self.assertEqual(sources, {'online', 'phone', 'walk_in'})
        self.assertGreaterEqual(self.scalar('SELECT COUNT(*) FROM reservations WHERE confirmed_at IS NOT NULL'), 4)

    def test_today_opens_with_a_full_shift(self):
        today = app.local_today(self.db, 1)
        timeline = self.call('timeline', {'date': today.isoformat()})
        self.assertGreaterEqual(len(timeline['bookings']), 6)
        self.assertTrue(timeline['tight'], 'one table hands over with a 10-minute gap')
        actions = self.call('actions')['actions']
        self.assertGreaterEqual(len(actions), 3, [a['kind'] for a in actions])

    def test_waiting_list_has_more_than_one_state(self):
        statuses = {row[0] for row in self.db.execute('SELECT DISTINCT status FROM waitlist_requests')}
        self.assertTrue({'active', 'notified'} <= statuses, statuses)
        # Both venues that have a manager open with a list to work through.
        for manager, venue in ((self.manager, 1), ({'id': 5, 'role': 'manager', 'restaurant_id': 2}, 2)):
            self.assertTrue(self.call('waitlist', user=manager)['requests'], 'venue %d has no one waiting' % venue)

    def test_sora_dining_keeps_its_monday_shut(self):
        mondays = [row[0] for row in self.db.execute(
            "SELECT COUNT(*) FROM reservations WHERE restaurant_id=3 "
            "AND CAST(strftime('%w', date(start_at,'+480 minutes')) AS INTEGER)=1 GROUP BY date(start_at,'+480 minutes')")]
        self.assertEqual(sum(mondays), 0, 'the counter is shut on Mondays, history included')

    def test_sold_out_sessions_are_one_click_away(self):
        ember_day = app.local_today(self.db, 2) + dt.timedelta(days=7)
        start = app.to_utc(dt.datetime.combine(ember_day, dt.time(20, 0)), 480).isoformat(timespec='minutes')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM reservations WHERE restaurant_id=2 AND start_at=?', (start,)),
                         self.scalar('SELECT COUNT(*) FROM dining_tables WHERE restaurant_id=2'),
                         'every Ember table is taken at eight, so "fully booked" needs no setup')

        day = app.local_today(self.db, 3) + dt.timedelta(days=6)
        while not self.db.execute('SELECT 1 FROM service_periods WHERE restaurant_id=3 AND weekday=?',
                                  (day.weekday(),)).fetchone():
            day += dt.timedelta(days=1)
        page = self.call('restaurants/3', {'date': day.isoformat(), 'party_size': 2}, self.customer)
        self.assertEqual(page['slots'], [], 'the whole counter is sold out that day')
        self.assertEqual({slot['status'] for slot in page['grid']}, {'full'})


class StorySeedTests(SeedCase):
    """The minimal profile: one row per edge case, on a floor quiet enough to stage."""

    profile = 'story'

    def test_story_keeps_the_scripted_rows(self):
        rows = {rid: n for rid, n in self.db.execute(
            'SELECT restaurant_id, COUNT(*) FROM reservations GROUP BY restaurant_id')}
        self.assertEqual(rows, {1: 8, 2: 7, 3: 4},
                         'Jade stays the story; Ember has a sold-out evening, Sora a sold-out day')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM reservations'), 19)

    def test_story_leaves_a_quiet_floor(self):
        """The tests rely on this: a table nobody else has taken."""
        start = app.to_utc(dt.datetime.combine(app.local_today(self.db, 1) + dt.timedelta(days=3),
                                               dt.time(19, 0)), 480).isoformat(timespec='minutes')
        free = self.call('availability', {'restaurant_id': 1, 'start_at': start, 'party_size': 2, 'duration': 90})
        self.assertTrue(free['open'])
        self.assertTrue(free['tables'], 'a test must be able to book a table three days out')


if __name__ == '__main__':
    unittest.main()
