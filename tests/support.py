"""Shared fixtures for the TableWise API tests.

Every test drives the same entry point the HTTP layer uses (`dispatch`), so the
assertions describe user-visible behaviour rather than internal helpers.
"""
import datetime as dt
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import app  # noqa: E402


TIMEZONE = 480  # every venue in the demo runs on Hong Kong time


def frozen_now(hour=12, minute=40):
    """Today at a fixed wall-clock time, as naive UTC.

    Tests describe events relative to `now` ("a sitting that ended ten minutes
    ago"), so they must not depend on the moment the suite happens to run. 12:40
    sits inside Jade & Juniper's lunch service, which is the busiest window.
    """
    local = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0) + dt.timedelta(minutes=TIMEZONE)
    return local.replace(hour=hour, minute=minute, second=0) - dt.timedelta(minutes=TIMEZONE)


def local_iso(hour, minute=0, days=1, restaurant=1):
    """UTC text for a wall-clock time on the venue's own clock."""
    db = app.connect()
    try:
        offset = app.offset_of(db, restaurant)
        day = app.local_today(db, restaurant) + dt.timedelta(days=days)
    finally:
        db.close()
    return app.to_utc(dt.datetime.combine(day, dt.time(hour, minute)), offset).isoformat(timespec='minutes')


def next_local(weekday, restaurant=1):
    """The next local date falling on `weekday` (0=Monday) strictly after today."""
    db = app.connect()
    try:
        day = app.local_today(db, restaurant)
    finally:
        db.close()
    for offset in range(1, 8):
        candidate = day + dt.timedelta(days=offset)
        if candidate.weekday() == weekday:
            return candidate
    return day


class ApiCase(unittest.TestCase):
    customer = {'id': 1, 'role': 'customer', 'restaurant_id': None}
    other_customer = {'id': 3, 'role': 'customer', 'restaurant_id': None}
    manager = {'id': 2, 'role': 'manager', 'restaurant_id': 1}
    co_manager = {'id': 4, 'role': 'manager', 'restaurant_id': 1}
    other_manager = {'id': 5, 'role': 'manager', 'restaurant_id': 2}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        app.DB = str(Path(self._tmp.name) / 'test.db')
        app.SESSIONS.clear()
        self._own_tables = 0
        self.set_clock(12, 40)
        # The scripted profile: one row per edge case, and a floor quiet enough for
        # a test to stage its own scenario. See tests/test_seed.py for the dense one.
        app.init_db('story')

    def set_clock(self, hour, minute=0):
        """Pin the application clock so time-window rules are testable."""
        stamp = frozen_now(hour, minute)
        app.now = lambda: stamp
        return stamp

    def tearDown(self):
        self._tmp.cleanup()

    def call(self, path, data=None, user=None, method=None):
        db = app.connect()
        try:
            return app.dispatch('/api/' + path, method or ('POST' if data else 'GET'), data or {},
                                self.customer if user is None else user, db)
        finally:
            db.close()

    def expect(self, status, function, *args, **kwargs):
        with self.assertRaises(app.APIError) as ctx:
            function(*args, **kwargs)
        self.assertEqual(ctx.exception.status, status, ctx.exception.message)

    def book(self, table=2, hour=12, minute=0, days=3, party=2, duration=90, user=None):
        response = self.call('reservations', {'table_id': table, 'start_at': local_iso(hour, minute, days), 'party_size': party, 'duration': duration}, user)
        return response['id']

    def insert(self, sql, args):
        """Direct write for states the API refuses to create (e.g. already past, still booked)."""
        db = app.connect()
        try:
            return db.execute(sql, args).lastrowid
        finally:
            db.close()

    def scalar(self, sql, args=()):
        db = app.connect()
        try:
            return db.execute(sql, args).fetchone()[0]
        finally:
            db.close()

    def own_table(self, label=None, capacity=6, restaurant=1):
        """A table the demo data does not use, so a test can stage its own floor.

        The seed already books the real floor; a test that needs "a free table at
        19:00" only had one because the demo data was small. Creating the table
        makes the condition explicit, and keeps the test independent of how much
        data `--init` writes.
        """
        if label is None:
            label = 'T%02d' % (90 + self._own_tables)
        self._own_tables += 1
        manager = self.manager if restaurant == 1 else self.other_manager
        self.call('tables', {'label': label, 'capacity': capacity}, method='POST', user=manager)
        return self.scalar('SELECT id FROM dining_tables WHERE restaurant_id=? AND label=?', (restaurant, label))

    def own_customer(self, name='Nia Fresh', outcomes=(), restaurant=1, table=None, hour=12):
        """A diner no other test row touches, plus the completed visits you ask for.

        `outcomes` is the history the test wants to reason about, newest last; the
        risk profile is refreshed from it exactly like the application does, so
        "flagged after three visits" is the rule's answer rather than the seed's.
        """
        email = name.lower().replace(' ', '.') + '@test.local'
        user_id = self.insert('INSERT INTO users(email,name,password,role) VALUES(?,?,?,?)',
                              (email, name, app.password('Demo12345!'), 'customer'))
        visited = table
        for index, outcome in enumerate(outcomes):
            if visited is None:
                visited = self.own_table(capacity=4, restaurant=restaurant)
            self.record_outcome(user_id, visited, days=-(index + 1), outcome=outcome,
                                hour=hour, restaurant=restaurant)
        self.refresh_risk(user_id)
        return {'id': user_id, 'role': 'customer', 'restaurant_id': None}

    def record_outcome(self, user_id, table, days, outcome, hour=12, duration=60, restaurant=1):
        """A finished visit: the reservation and the attendance row that resolves it."""
        start = local_iso(hour, 0, days, restaurant=restaurant)
        end = (dt.datetime.fromisoformat(start) + dt.timedelta(minutes=duration)).isoformat(timespec='minutes')
        booking = self.insert("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status,source) "
                              "VALUES(?,?,(SELECT restaurant_id FROM dining_tables WHERE id=?),?,?,2,?,'online')",
                              (user_id, table, table, start, end, outcome))
        self.insert('INSERT INTO attendance_records(reservation_id,outcome,recorded_by,recorded_at) VALUES(?,?,2,?)',
                    (booking, outcome, self.minutes_ago(0)))
        return booking

    def refresh_risk(self, user_id):
        db = app.connect()
        try:
            app.refresh_risk(db, user_id)
        finally:
            db.close()

    def minutes_ago(self, minutes):
        return (app.now() - dt.timedelta(minutes=minutes)).isoformat(timespec='minutes')

    def unresolved_booking(self, table=4, minutes_since_end=10):
        """A 60-minute sitting that has ended but whose outcome is unrecorded.

        Fixed at 11:30-12:30 on the frozen clock (12:40), so the row is inside the
        venue's lunch service: the schema refuses anything else.
        """
        end = self.minutes_ago(minutes_since_end)
        start = (dt.datetime.fromisoformat(end) - dt.timedelta(minutes=60)).isoformat(timespec='minutes')
        return self.insert('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size) '
                           'VALUES(3,?,(SELECT restaurant_id FROM dining_tables WHERE id=?),?,?,2)',
                           (table, table, start, end))

    def periods(self, weekday=0, restaurant=1):
        db = app.connect()
        try:
            return [dict(r) for r in db.execute(
                'SELECT * FROM service_periods WHERE restaurant_id=? AND weekday=? ORDER BY open_min', (restaurant, weekday))]
        finally:
            db.close()
