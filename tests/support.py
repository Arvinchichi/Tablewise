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
        app.init_db()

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

    def minutes_ago(self, minutes):
        return (app.now() - dt.timedelta(minutes=minutes)).isoformat(timespec='minutes')

    def unresolved_booking(self, table=4, minutes_since_end=10):
        """A booking whose service window has closed but whose outcome is unrecorded."""
        end = self.minutes_ago(minutes_since_end)
        start = (dt.datetime.fromisoformat(end) - dt.timedelta(minutes=90)).isoformat(timespec='minutes')
        return self.insert('INSERT INTO reservations(user_id,table_id,start_at,end_at,party_size) VALUES(3,?,?,?,2)', (table, start, end))
