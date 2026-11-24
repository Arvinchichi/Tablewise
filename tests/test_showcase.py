"""The showcase profile: dense enough for every screen, still deterministic.

`--profile demo` stays the nine-row story the walkthrough uses. This suite only
guards the optional showcase layer, so a broken plan row fails here instead of
showing up as a half-empty Insights page during a demo.
"""
import tempfile
import unittest
from pathlib import Path

import app
from support import frozen_now


class ShowcaseSeedTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app.DB = str(Path(self._tmp.name) / 'showcase.db')
        app.SESSIONS.clear()
        app.now = lambda: frozen_now(12, 40)
        app.init_db(showcase=True)
        self.db = app.connect()
        self.manager = {'id': 2, 'role': 'manager', 'restaurant_id': 1}

    def tearDown(self):
        self.db.close()
        self._tmp.cleanup()

    def scalar(self, sql, args=()):
        return self.db.execute(sql, args).fetchone()[0]

    def call(self, path, data=None, user=None):
        return app.dispatch('/api/' + path, 'GET', data or {}, user or self.manager, self.db)

    def test_showcase_fills_four_weeks_without_touching_the_demo_story(self):
        self.assertGreaterEqual(self.scalar('SELECT COUNT(*) FROM reservations'), 150)
        self.assertTrue(self.scalar("SELECT COUNT(*) FROM reservations WHERE status='booked'") >= 25)
        for status in ('attended', 'no_show', 'cancelled'):
            self.assertTrue(self.scalar('SELECT COUNT(*) FROM reservations WHERE status=?', (status,)) > 0)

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
        self.assertGreaterEqual(sum(1 for day in series if day['bookings']), 12,
                                'the 30-day chart needs more than a few isolated points')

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

    def test_default_demo_keeps_its_story_and_gains_the_sold_out_examples(self):
        app.DB = str(Path(self._tmp.name) / 'demo.db')
        app.init_db()
        demo = app.connect()
        try:
            rows = {rid: n for rid, n in demo.execute(
                'SELECT restaurant_id, COUNT(*) FROM reservations GROUP BY restaurant_id')}
            self.assertEqual(rows, {1: 8, 2: 7, 3: 4},
                             'Jade stays the story; Ember has a sold-out evening, Sora a sold-out day')
            self.assertEqual(demo.execute('SELECT COUNT(*) FROM reservations').fetchone()[0], 19)
        finally:
            demo.close()


if __name__ == '__main__':
    unittest.main()
