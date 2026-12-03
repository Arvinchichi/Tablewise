"""TableWise: dependency-free WSGI application. All stored timestamps are UTC."""
import datetime as dt
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import seed_bulk
import sqlite3
from http.cookies import SimpleCookie
from wsgiref.simple_server import make_server, WSGIServer
from socketserver import ThreadingMixIn

ROOT = Path(__file__).parent
DB = os.environ.get('DATABASE_PATH', str(ROOT / 'restaurant.db'))
SCHEMA_VERSION = 10  # v10: overlap triggers avoid an SQLite 3.38 IN+range planner bug.
SESSIONS = {}  # Single-process demo sessions; restart requires login again.
DURATIONS = (60, 90, 120)  # the sittings a venue may sell
GRIDS = (15, 30, 45, 60, 90, 120)  # allowed spacing of offered start times
DEFAULT_DURATION = 90
NO_SHOW_RATIO = .3
NO_SHOW_MIN_SAMPLES = 3
LATE_GRACE_MIN = 15
IMMINENT_MIN = 60
TURN_MIN = 15

STATIC_FILES = {
    '/': ('index.html', 'text/html'),
    '/app.js': ('app.js', 'text/javascript'),
    '/core.js': ('core.js', 'text/javascript'),
    '/manager.js': ('manager.js', 'text/javascript'),
    '/customer.js': ('customer.js', 'text/javascript'),
    '/base.css': ('base.css', 'text/css'),
    '/manager.css': ('manager.css', 'text/css'),
    '/customer.css': ('customer.css', 'text/css'),
}


def now():
    return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0)


def connect():
    db = sqlite3.connect(DB, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('PRAGMA busy_timeout=15000')
    return db


def password(value, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + ':' + hashlib.pbkdf2_hmac('sha256', value.encode(), salt.encode(), 200000).hex()


def refresh_risk(db, uid):
    # Most recent 20 completed bookings, across restaurants. Cancellations excluded.
    row = db.execute("SELECT COUNT(*) n,COALESCE(SUM(status='no_show'),0) s FROM (SELECT status FROM reservations WHERE user_id=? AND status IN ('attended','no_show') ORDER BY start_at DESC,id DESC LIMIT 20)", (uid,)).fetchone()
    n, s = row['n'], row['s']
    db.execute('INSERT OR REPLACE INTO risk_profiles VALUES(?,?,?,?,?)', (uid, n, s, int(n >= NO_SHOW_MIN_SAMPLES and s / n >= NO_SHOW_RATIO), now().isoformat(timespec='minutes')))


# ---------------------------------------------------------------------------
# Local time helpers. Service periods are wall-clock minutes on the venue.
# ---------------------------------------------------------------------------

def offset_of(db, rid):
    row = db.execute('SELECT utc_offset_min FROM restaurants WHERE id=?', (rid,)).fetchone()
    return row[0] if row else 0


def table_venue(db, table_id):
    """The restaurant that owns a table: the value reservations.restaurant_id copies."""
    return db.execute('SELECT restaurant_id FROM dining_tables WHERE id=?', (table_id,)).fetchone()[0]


def to_local(utc_iso, off):
    return dt.datetime.fromisoformat(utc_iso) + dt.timedelta(minutes=off)


def to_utc(local_dt, off):
    return (local_dt - dt.timedelta(minutes=off)).replace(microsecond=0)


def local_today(db, rid):
    return to_local(now().isoformat(timespec='minutes'), offset_of(db, rid)).date()


def clock_of(minutes):
    return '%02d:%02d' % (minutes // 60, minutes % 60)


def venue_durations(db, rid):
    """The sittings this venue sells, shortest first."""
    return [row[0] for row in db.execute('SELECT minutes FROM venue_durations WHERE restaurant_id=? ORDER BY minutes', (rid,))]


def venue_grid(db, rid):
    row = db.execute('SELECT slot_interval_min FROM restaurants WHERE id=?', (rid,)).fetchone()
    return row[0] if row else 30


def require_duration(db, rid, minutes):
    offered = venue_durations(db, rid)
    require(minutes in offered, 400,
            'This restaurant offers ' + ', '.join(str(value) + '-minute' for value in offered) + ' sittings')


def periods_of(db, rid):
    return [dict(row) for row in db.execute(
        'SELECT id,weekday,label,open_min,close_min FROM service_periods WHERE restaurant_id=? ORDER BY weekday,open_min', (rid,))]


def bookings_out_of_hours(db, rid):
    """Upcoming bookings that a change to the opening hours would strand."""
    stamp = now().isoformat(timespec='minutes')
    rows = db.execute("SELECT start_at,end_at FROM reservations "
                      "WHERE restaurant_id=? AND status='booked' AND start_at>?", (rid, stamp)).fetchall()
    return sum(1 for row in rows if not service_period_for(db, rid, row['start_at'], row['end_at']))


def service_period_for(db, rid, start_iso, end_iso):
    """The service period fully containing [start,end), or None."""
    off = offset_of(db, rid)
    start, end = to_local(start_iso, off), to_local(end_iso, off)
    if start.date() != end.date():
        return None
    return db.execute(
        'SELECT * FROM service_periods WHERE restaurant_id=? AND weekday=? AND open_min<=? AND close_min>=? ORDER BY open_min LIMIT 1',
        (rid, start.weekday(), start.hour * 60 + start.minute, end.hour * 60 + end.minute)).fetchone()


def free_tables(db, rid, start_iso, end_iso, party):
    return db.execute(
        "SELECT t.id,t.label,t.capacity FROM dining_tables t WHERE t.restaurant_id=? AND t.active=1 AND t.capacity>=? "
        "AND NOT EXISTS(SELECT 1 FROM reservations r WHERE r.table_id=t.id AND r.status!='cancelled' AND r.start_at<? AND r.end_at>?) "
        "ORDER BY t.capacity,t.id", (rid, party, end_iso, start_iso)).fetchall()


def day_slots(db, rid, day, party, duration, limit=3, label=None):
    """Earliest bookable local start times on a date, as ISO UTC strings."""
    off = offset_of(db, rid)
    grid = venue_grid(db, rid)
    out = []
    query = 'SELECT * FROM service_periods WHERE restaurant_id=? AND weekday=?'
    args = [rid, day.weekday()]
    if label:
        query += ' AND label=?'
        args.append(label)
    for period in db.execute(query + ' ORDER BY open_min', args).fetchall():
        for minutes in range(period['open_min'], period['close_min'] - duration + 1, grid):
            start = to_utc(dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60)), off)
            if start <= now():
                continue
            end = start + dt.timedelta(minutes=duration)
            if free_tables(db, rid, start.isoformat(timespec='minutes'), end.isoformat(timespec='minutes'), party):
                out.append(start.isoformat(timespec='minutes'))
                if len(out) >= limit:
                    return out
    return out


def day_grid(db, rid, day, party, duration):
    """Every start time the venue's grid offers that day, with its state.

    `day_slots` stops at the first few bookable times, which is right for a
    suggestion but hides the rest of the evening. This walks the whole grid so the
    diner page can show a full 19:00 as full, or say that lunch is over, instead of
    leaving a gap where a time used to be.
    """
    off = offset_of(db, rid)
    grid = venue_grid(db, rid)
    stamp = now()
    rows = []
    periods = db.execute('SELECT * FROM service_periods WHERE restaurant_id=? AND weekday=? ORDER BY open_min',
                         (rid, day.weekday())).fetchall()
    for period in periods:
        for minutes in range(period['open_min'], period['close_min'] - duration + 1, grid):
            start = to_utc(dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60)), off)
            end = start + dt.timedelta(minutes=duration)
            start_iso = start.isoformat(timespec='minutes')
            if start <= stamp:
                status = 'past'
            elif free_tables(db, rid, start_iso, end.isoformat(timespec='minutes'), party):
                status = 'open'
            else:
                status = 'full'
            rows.append({'start_at': start_iso, 'label': clock_of(minutes),
                         'meal': period['label'], 'status': status})
    return rows


def guest_rule():
    return {'completed_window': 20, 'min_samples': NO_SHOW_MIN_SAMPLES, 'ratio': NO_SHOW_RATIO}


def insight_window(data, today):
    """The reporting window: `days` back from today, or an explicit from/to range."""
    if data.get('from') or data.get('to'):
        try:
            first = dt.date.fromisoformat(str(data.get('from') or ''))
            last = dt.date.fromisoformat(str(data.get('to') or ''))
        except ValueError:
            raise APIError(400, 'Invalid date range')
        require(first <= last, 400, 'The start date must be on or before the end date')
        require(last <= today, 400, 'The window cannot end after today')
        require((last - first).days + 1 <= 366, 400, 'Pick a window of a year or less')
        return first, last
    try:
        days = int(data.get('days') or 30)
    except (TypeError, ValueError):
        raise APIError(400, 'Invalid range')
    require(7 <= days <= 365, 400, 'Pick between 7 and 365 days')
    return today - dt.timedelta(days=days - 1), today


def period_fields(data):
    """Validate the four fields that describe one service period."""
    try:
        weekday = int(data['weekday'])
        label = str(data['label']).strip()
        open_min = int(data['open_min'])
        close_min = int(data['close_min'])
    except (KeyError, TypeError, ValueError):
        raise APIError(400, 'Service hours need a weekday, a name and a start and end time')
    require(0 <= weekday <= 6 and 0 <= open_min < close_min <= 1440 and 1 <= len(label) <= 24, 400,
            'Service hours need a weekday, a name and an end after the start')
    return weekday, label, open_min, close_min


def ensure_free_slot(db, rid, weekday, label, open_min, close_min, exclude=None):
    """No two periods may overlap or share a name on the same weekday."""
    clash = db.execute('SELECT label,open_min,close_min FROM service_periods WHERE restaurant_id=? AND weekday=? '
                       'AND id<>? AND open_min<? AND close_min>?',
                       (rid, weekday, exclude or -1, close_min, open_min)).fetchone()
    if clash:
        raise APIError(409, 'Overlaps ' + clash['label'] + ' (' + clock_of(clash['open_min']) + '\u2013' + clock_of(clash['close_min']) + ')')
    if db.execute('SELECT 1 FROM service_periods WHERE restaurant_id=? AND weekday=? AND label=? AND id<>?',
                  (rid, weekday, label, exclude or -1)).fetchone():
        raise APIError(409, 'A period with that name already exists that day')


def _nth_table(db, rid, index):
    return db.execute('SELECT id FROM dining_tables WHERE restaurant_id=? ORDER BY label', (rid,)).fetchall()[index - 1][0]


def _slot_bounds(db, rid, day, minutes, duration=90):
    start = to_utc(dt.datetime.combine(day, dt.time(minutes // 60, minutes % 60)), offset_of(db, rid))
    return start, start + dt.timedelta(minutes=duration)


def _demo_past_status(offset, index, user_id):
    """Mostly attended, with one guest whose recent record earns the no-show badge.

    Alex (user 1) had a clean month and then a bad ten days - exactly the pattern
    the risk rule exists to surface. Taylor (user 3) is the well-behaved control.
    """
    if user_id == 1:
        if offset <= 10 and (offset + index) % 2 == 0:
            return 'no_show'
    elif (offset * 2 + index) % 9 == 0:
        return 'no_show'
    if (offset * 5 + index) % 19 == 0:
        return 'cancelled'
    return 'attended'


def _seed_demo_row(db, rid, table_id, user_id, party, day, minutes, status, source, note, manager, confirm=False, duration=90):
    start, end = _slot_bounds(db, rid, day, minutes, duration)
    start_iso, end_iso = start.isoformat(timespec='minutes'), end.isoformat(timespec='minutes')
    capacity = db.execute('SELECT capacity FROM dining_tables WHERE id=?', (table_id,)).fetchone()[0]
    if party > capacity:
        return False   # a plan row that does not fit this table is simply skipped
    busy = db.execute("SELECT 1 FROM reservations WHERE table_id=? AND status!='cancelled' "
                      "AND start_at<? AND end_at>? LIMIT 1", (table_id, end_iso, start_iso)).fetchone()
    if busy:
        return False   # one of the scripted demo rows already owns that table
    stamp = now().isoformat(timespec='minutes')
    row = db.execute(
        "INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status,source,note,"
        "confirmed_at,confirmed_by) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (user_id, table_id, rid, start_iso, end_iso, party, status, source, note,
         stamp if confirm else None, manager if confirm else None)).lastrowid
    if status in ('attended', 'no_show'):
        db.execute('INSERT INTO attendance_records(reservation_id,outcome,recorded_by,recorded_at) VALUES(?,?,?,?)',
                   (row, status, manager, (end + dt.timedelta(minutes=10)).isoformat(timespec='minutes')))
    return True


def seed_demo(db, today, history_days=365):
    """Fill the demo venues with a year of business: what `--init` builds by default.

    `init_db('story')` is the minimal scripted set the tests drive: nine rows, one
    per edge case. This layer keeps those rows and adds enough density that Today,
    the ledger, insights and the waiting list all have something to show - and
    enough history that the venue indexes earn their keep rather than scanning a
    handful of rows. Everything stays deterministic - no random seed - and goes
    through the same triggers as a real booking.
    """
    jade = [
        # minutes, table index (1-6), party, source, note
        (690, 1, 2, 'online', None),                                  # 11:30
        (720, 3, 4, 'phone', 'Birthday cake in the walk-in.'),
        (750, 5, 6, 'online', 'Large table by the window.'),
        (780, 2, 2, 'walk_in', None),
        (1050, 4, 4, 'online', None),                                 # 17:30, hands over to 19:10
        (1080, 6, 8, 'phone', 'Company dinner, one bill.'),
        (1110, 5, 6, 'online', None),
        (1140, 2, 2, 'walk_in', None),
        (1150, 4, 4, 'online', 'Ten-minute handover on T04.'),
        (1200, 1, 2, 'phone', None),
        (1230, 3, 4, 'online', None),
    ]
    ember = [
        (720, 3, 4, 'online', None),
        (1080, 1, 2, 'phone', None),
        (1140, 5, 6, 'online', None),
        (1200, 4, 4, 'walk_in', None),
    ]
    # The omakase counter: two eight-seat tables, one 120-minute sitting, dinner
    # only, shut on Mondays. It gets a history too, otherwise insights compares two
    # venues and says nothing about the third.
    sora = [
        (1080, 1, 8, 'online', None),                                 # 18:00
        (1200, 2, 8, 'online', 'One guest is vegetarian.'),
        (1080, 2, 8, 'phone', None),
    ]
    venues = [(1, 2, jade, 90), (2, 5, ember, 90), (3, 2, sora, 120)]
    now_iso = now().isoformat(timespec='minutes')
    # Which slots fill first on a busy night, so a quiet day loses the late tables
    # instead of always looking like a half-finished lunch.
    orders = {1: [7, 5, 10, 2, 4, 8, 0, 9, 6, 3, 1], 2: [2, 0, 3, 1], 3: [0, 2, 1]}
    # Weekday demand (Mon=0): a full Saturday, a slow Monday, a visible weekend shape.
    curve = {0: 5, 1: 6, 2: 6, 3: 7, 4: 9, 5: 11, 6: 8}

    def booked_slots(rid, plan, day, offset):
        if rid == 3 and day.weekday() == 0:
            return []                              # Sora Dining is shut on Mondays
        base = curve[day.weekday()]
        wobble = (offset * 5) % 3 - 1          # -1 / 0 / +1, deterministic
        bump = 2 if offset % 9 == 0 else 0     # the occasional busy night
        dip = 2 if offset % 11 == 0 else 0     # and the occasional washout
        # Demand per weekday, then spread over the plan: the counter and the grill
        # have fewer sittings to sell than Jade, so they top out lower.
        demand = max(3, base + wobble + bump - dip)
        if rid != 1:
            demand = max(1, round(demand * len(plan) / len(jade)))
        return orders[rid][:min(len(plan), demand)]

    for offset in range(1, history_days + 1):
        day = today - dt.timedelta(days=offset)
        for rid, manager, plan, duration in venues:
            for index in booked_slots(rid, plan, day, offset):
                minutes, table_index, party, source, note = plan[index]
                user_id = 1 if index % 2 == 0 else 3
                status = _demo_past_status(offset, index, user_id)
                _seed_demo_row(db, rid, _nth_table(db, rid, table_index), user_id,
                                   party, day, minutes, status, source, note, manager, duration=duration)

    for offset in range(1, 4):
        day = today + dt.timedelta(days=offset)
        for rid, manager, plan, duration in venues:
            for index in booked_slots(rid, plan, day, offset):
                minutes, table_index, party, source, note = plan[index]
                _seed_demo_row(db, rid, _nth_table(db, rid, table_index), 1 if index % 2 == 0 else 3,
                                   party, day, minutes, 'booked', source, note, manager,
                                   duration=duration, confirm=(index + offset) % 4 == 1 and rid != 3)

    # Today: reconcile against the clock, so the shift opens with work in progress
    # rather than with eight rows that all claim to be resolved.
    for rid, manager, plan, duration in venues:
        if rid == 3 and today.weekday() == 0:
            continue
        for index, (minutes, table_index, party, source, note) in enumerate(plan):
            start, end = _slot_bounds(db, rid, today, minutes, duration)
            start_iso, end_iso = start.isoformat(timespec='minutes'), end.isoformat(timespec='minutes')
            if index == 10:
                status, confirm = 'cancelled', False
            elif end_iso <= now_iso:
                # One ended sitting is deliberately left unresolved (index 3).
                status, confirm = ('booked' if index == 3 else 'attended'), False
            else:
                status = 'booked'
                # Sora Dining has no manager, so nobody confirms its counter sittings.
                confirm = start_iso > now_iso and index in (1, 6) and rid != 3
            _seed_demo_row(db, rid, _nth_table(db, rid, table_index), 1 if index % 2 == 0 else 3,
                               party, today, minutes, status, source, note, manager, confirm, duration)

    for rid, days, open_min, close_min, party, status, note in [
        (1, 2, 1140, 1230, 2, 'active', 'Any table near the window.'),
        (1, 3, 690, 780, 4, 'notified', 'Birthday, would love the corner table.'),
        (1, 5, 1080, 1170, 6, 'active', 'Large party, flexible on the time.'),
        (2, 4, 1080, 1200, 4, 'active', 'Grill counter if it frees up.'),
    ]:
        db.execute('INSERT INTO waitlist_requests(user_id,restaurant_id,date,from_min,to_min,party_size,note,status,created_at) '
                   'VALUES(?,?,?,?,?,?,?,?,?)',
                   (1, rid, (today + dt.timedelta(days=days)).isoformat(), open_min, close_min, party, note, status, now_iso))

    for uid in (1, 3):
        refresh_risk(db, uid)


def init_db(profile='demo'):
    """Build the database.

    `demo` is what `--init` gives you: three venues with their own configuration,
    a year of trade, the edge cases the walkthrough needs, and two sold-out
    sessions. `story` keeps only the scripted rows - nine bookings, one per case -
    which is what the test suite and a line-by-line code walkthrough drive.
    """
    if profile not in ('demo', 'story'):
        raise ValueError('Unknown seed profile: ' + str(profile))
    db = connect()
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript((ROOT / 'schema.sql').read_text())
        db.execute('BEGIN IMMEDIATE')
        venues = [('Jade & Juniper', 'Modern Chinese', 'Central', "12 Queen's Road Central", '+852 2123 4567', '$$$', 'Contemporary Cantonese cooking in a quiet dining room above the tram line.'),
                  ('Ember Kitchen', 'Contemporary Grill', 'Kowloon', '88 Nathan Road, Tsim Sha Tsui', '+852 2734 5500', '$$', 'Wood-fired grill, natural wine list and a long marble counter.'),
                  ('Sora Dining', 'Japanese', 'Wan Chai', '5 Harbour Road', '+852 2876 9000', '$$$$', 'Seasonal omakase counter, eight seats per sitting.')]
        restaurants = {}
        for name, cuisine, location, address, phone, price, description in venues:
            restaurants[name] = db.execute('INSERT INTO restaurants(name,cuisine,location,address,phone,price_level,description,utc_offset_min) VALUES(?,?,?,?,?,?,?,480)', (name, cuisine, location, address, phone, price, description)).lastrowid
        # Jade & Juniper has two managers, Ember Kitchen one, Sora Dining none (a store without a manager).
        accounts = [('customer@demo.test', 'Alex Chen', 'customer', None),
                    ('manager@demo.test', 'Jamie Wong', 'manager', restaurants['Jade & Juniper']),
                    ('other@demo.test', 'Taylor Lee', 'customer', None),
                    ('manager2@demo.test', 'Robin Chan', 'manager', restaurants['Jade & Juniper']),
                    ('manager3@demo.test', 'Sam Patel', 'manager', restaurants['Ember Kitchen']),
                    ('newbie@demo.test', 'Mia Chen', 'customer', None)]
        for email, name, role, rid in accounts:
            db.execute('INSERT INTO users(email,name,password,role,restaurant_id) VALUES(?,?,?,?,?)', (email, name, password('Demo12345!'), role, rid))
        # Three venues, three configurations: the grid, the sittings, the tables and
        # the hours are per-venue settings, and the demo has to show that they differ.
        configs = {
            'Jade & Juniper': {'grid': 30, 'durations': (60, 90, 120), 'tables': (2, 2, 4, 4, 6, 8),
                               'weekdays': range(0, 7), 'lunch': (690, 870), 'dinner': (1050, 1320)},
            'Ember Kitchen': {'grid': 15, 'durations': (60, 90), 'tables': (2, 2, 4, 4, 6, 8),
                              'weekdays': range(0, 7), 'lunch': (720, 870), 'dinner': (1020, 1380)},
            # The omakase counter: two eight-seat tables, one 120-minute sitting,
            # dinner only, closed on Mondays.
            'Sora Dining': {'grid': 30, 'durations': (120,), 'tables': (8, 8),
                            'weekdays': range(1, 7), 'lunch': None, 'dinner': (1080, 1350)},
        }
        for index, name in enumerate(restaurants):
            rid = restaurants[name]
            cfg = configs[name]
            db.execute('UPDATE restaurants SET slot_interval_min=? WHERE id=?', (cfg['grid'], rid))
            for minutes in cfg['durations']:
                db.execute('INSERT INTO venue_durations(restaurant_id,minutes) VALUES(?,?)', (rid, minutes))
            for i, cap in enumerate(cfg['tables'], 1):
                db.execute('INSERT INTO dining_tables(restaurant_id,label,capacity) VALUES(?,?,?)', (rid, f'T{i:02}', cap))
            for weekday in cfg['weekdays']:
                if cfg['lunch']:
                    db.execute('INSERT INTO service_periods(restaurant_id,weekday,label,open_min,close_min) VALUES(?,?,?,?,?)',
                               (rid, weekday, 'Lunch', cfg['lunch'][0], cfg['lunch'][1]))
                db.execute('INSERT INTO service_periods(restaurant_id,weekday,label,open_min,close_min) VALUES(?,?,?,?,?)',
                           (rid, weekday, 'Dinner', cfg['dinner'][0], cfg['dinner'][1]))
        # Seed completed history so the no-show rule is demonstrable (4 outcomes, 2 no-shows).
        # The channels are mixed so the source breakdown has something to divide.
        today = local_today(db, 1)
        for i, (status, source) in enumerate([('no_show', 'online'), ('attended', 'phone'),
                                              ('attended', 'walk_in'), ('no_show', 'online')]):
            start = to_utc(dt.datetime.combine(today - dt.timedelta(days=i + 1), dt.time(12, 0)), 480)
            res = db.execute('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status,source) VALUES(1,1,?,?,?,2,?,?)',
                             (table_venue(db, 1), start.isoformat(timespec='minutes'), (start + dt.timedelta(hours=1)).isoformat(timespec='minutes'), status, source)).lastrowid
            db.execute('INSERT INTO attendance_records(reservation_id,outcome,recorded_by,recorded_at) VALUES(?,?,2,?)', (res, status, now().isoformat(timespec='minutes')))
        # Upcoming bookings give each manager dashboard something to act on.
        upcoming = [(2, 2, 1, 1, 18, 0, 90, 'Anniversary — a candle on the table please.', 'online'),
                    (5, 4, 1, 2, 19, 30, 90, None, 'online'),
                    (9, 3, 3, 1, 20, 0, 90, 'Window seat if possible.', 'phone')]
        for table_id, party, user_id, days, hour, minute, duration, note, source in upcoming:
            start = to_utc(dt.datetime.combine(today + dt.timedelta(days=days), dt.time(hour, minute)), 480)
            db.execute('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,note,source) VALUES(?,?,?,?,?,?,?,?)',
                       (user_id, table_id, table_venue(db, table_id), start.isoformat(timespec='minutes'), (start + dt.timedelta(minutes=duration)).isoformat(timespec='minutes'), party, note, source))
        # One booking later today, inside lunch service: the workspace opens with work
        # in progress instead of an empty shift. (Seeded rows go through the same
        # service-window trigger as real ones, so this cannot be a 3 a.m. sitting.)
        noon = to_utc(dt.datetime.combine(today, dt.time(12, 0)), 480)
        db.execute('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,note,source) VALUES(1,3,?,?,?,4,?,?)',
                   (table_venue(db, 3), noon.isoformat(timespec='minutes'), (noon + dt.timedelta(minutes=90)).isoformat(timespec='minutes'),
                    'Birthday cake in the walk-in.', 'phone'))
        # One booking cancelled today, so the collapsed "handled" list is not empty.
        evening = to_utc(dt.datetime.combine(today, dt.time(19, 0)), 480)
        db.execute("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status) VALUES(3,2,?,?,?,2,'cancelled')",
                   (table_venue(db, 2), evening.isoformat(timespec='minutes'), (evening + dt.timedelta(minutes=90)).isoformat(timespec='minutes')))
        db.execute('INSERT INTO waitlist_requests(user_id,restaurant_id,date,from_min,to_min,party_size,note,status,created_at) VALUES(3,1,?,?,?,?,?,?,?)',
                   ((today + dt.timedelta(days=1)).isoformat(), 1140, 1200, 2, 'Any table near the window.', 'active', now().isoformat(timespec='minutes')))
        # A sold-out evening and a sold-out day, so "fully booked" is one click away
        # instead of six manual bookings. Both are owned by guests other than the
        # customer demo account, whose own history stays the four-row story.
        # A sold-out evening at Ember (six tables, one sitting) sits on a date the
        # story rows do not touch, so "fully booked" is one click away without
        # disturbing the Jade walkthrough or the tests that edit its tables.
        sold_out_day = today + dt.timedelta(days=7)
        evening = to_utc(dt.datetime.combine(sold_out_day, dt.time(20, 0)), 480)
        ember_tables = [row[0] for row in db.execute('SELECT id FROM dining_tables WHERE restaurant_id=2 ORDER BY label')]
        for index, table_id in enumerate(ember_tables):
            db.execute("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status,source) "
                       "VALUES(?,?,2,?,?,2,'booked','online')",
                       (3 if index % 2 == 0 else 6, table_id, evening.isoformat(timespec='minutes'),
                        (evening + dt.timedelta(minutes=90)).isoformat(timespec='minutes')))
        # Sora has two counter tables and one 120-minute sitting, so filling the day
        # takes four bookings: 18:00-20:00 and 20:00-22:00 on each table blocks every
        # start time, and the customer page shows the whole day as sold out.
        sora_day = today + dt.timedelta(days=6)
        while not db.execute('SELECT 1 FROM service_periods WHERE restaurant_id=3 AND weekday=?',
                             (sora_day.weekday(),)).fetchone():
            sora_day += dt.timedelta(days=1)
        sora_tables = [row[0] for row in db.execute('SELECT id FROM dining_tables WHERE restaurant_id=3 ORDER BY label')]
        for index, table_id in enumerate(sora_tables):
            for start_min in (1080, 1200):
                start = to_utc(dt.datetime.combine(sora_day, dt.time(start_min // 60, start_min % 60)), 480)
                db.execute("INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,status,source) "
                           "VALUES(?,?,3,?,?,2,'booked','online')",
                           (3 if index == 0 else 6, table_id, start.isoformat(timespec='minutes'),
                            (start + dt.timedelta(minutes=120)).isoformat(timespec='minutes')))
        db.execute('INSERT INTO waitlist_requests(user_id,restaurant_id,date,from_min,to_min,party_size,note,status,created_at) VALUES(3,3,?,?,?,?,?,?,?)',
                   (sora_day.isoformat(), 1080, 1350, 2, 'Anything that opens up — we are flexible.', 'notified',
                    now().isoformat(timespec='minutes')))
        if profile == 'demo':
            seed_demo(db, today)
        refresh_risk(db, 1)
        db.commit()
        # Give the planner real statistics instead of its built-in guesses; on a
        # freshly seeded database sqlite_stat1 would otherwise not exist at all.
        db.execute('ANALYZE')
    finally:
        db.close()


def init_large(venues=12, customers=500, days=730, bookings=60000):
    """Create a fresh database with the large synthetic profile (see seed_bulk.py).

    Kept beside `init_db()` instead of behind a flag so the demo path that the
    test suite drives stays byte-for-byte what it always was.
    """
    db = connect()
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.executescript((ROOT / 'schema.sql').read_text())
        db.execute('BEGIN IMMEDIATE')
        counts = seed_bulk.seed_large(db, password=password, to_utc=to_utc, refresh_risk=refresh_risk,
                                      now_utc=now(), venues=venues, customers=customers,
                                      days=days, bookings=bookings)
        db.commit()
        db.execute('ANALYZE')
    finally:
        db.close()
    return counts


class APIError(Exception):
    def __init__(self, status, message, **extra):
        self.status, self.message, self.extra = status, message, extra


def require(condition, status, message):
    if not condition:
        raise APIError(status, message)


def interval(data):
    try:
        start = dt.datetime.fromisoformat(data['start_at'])
        if start.tzinfo:
            start = start.astimezone(dt.timezone.utc).replace(tzinfo=None)
        minutes = int(data.get('duration', DEFAULT_DURATION))
        party = int(data.get('party_size', 2))
        require(minutes in DURATIONS and 1 <= party <= 20, 400, 'Invalid duration or party size')
        require(start > now(), 400, 'Choose a future time')
        return (start.isoformat(timespec='minutes'), (start + dt.timedelta(minutes=minutes)).isoformat(timespec='minutes'),
                party, minutes)
    except (KeyError, ValueError, TypeError):
        raise APIError(400, 'Invalid booking details')



RESERVATION_SELECT = (
    "SELECT r.id,r.user_id,r.table_id,r.restaurant_id,r.start_at,r.end_at,r.party_size,r.status,r.note,"
    "r.source,r.confirmed_at,r.confirmed_by,s.name restaurant,t.label,t.capacity,u.name guest_name,"
    "(SELECT COUNT(*) FROM reservations h WHERE h.user_id=r.user_id AND h.restaurant_id=r.restaurant_id AND h.status='attended') guest_visits "
    "FROM reservations r JOIN dining_tables t ON t.id=r.table_id JOIN restaurants s ON s.id=r.restaurant_id "
    "JOIN users u ON u.id=r.user_id ")


def store_stats(db, restaurant_id):
    """Per-guest outcome counts within one restaurant, most recent 20 completed bookings.

    Scoped to a single venue on purpose: a manager must be able to explain a badge from
    evidence they can see, and no cross-venue history may leak through these numbers.
    """
    rows = db.execute(
        "SELECT user_id,COUNT(*) completed,SUM(no_show) no_shows FROM ("
        " SELECT h.user_id,(h.status='no_show') no_show,ROW_NUMBER() OVER (PARTITION BY h.user_id ORDER BY h.start_at DESC,h.id DESC) rn"
        " FROM reservations h"
        " WHERE h.restaurant_id=? AND h.status IN ('attended','no_show')) WHERE rn<=20 GROUP BY user_id", (restaurant_id,)).fetchall()
    return {r['user_id']: (r['completed'], r['no_shows']) for r in rows}


def is_flagged(completed, no_shows):
    return completed >= NO_SHOW_MIN_SAMPLES and no_shows / completed >= NO_SHOW_RATIO


def shape_reservation(row, stats=None):
    item = {k: row[k] for k in ('id', 'table_id', 'start_at', 'end_at', 'party_size', 'status', 'note', 'source',
                                'restaurant', 'label', 'capacity', 'confirmed_at')}
    item['restaurant_id'] = row['restaurant_id']
    item['confirmed'] = bool(row['confirmed_at'])
    completed, no_shows = (stats or {}).get(row['user_id'], (0, 0))
    item['guest'] = {'name': row['guest_name'], 'completed': completed, 'no_shows': no_shows,
                     'flagged': is_flagged(completed, no_shows), 'visits': row['guest_visits'],
                     'returning': row['guest_visits'] > 0, 'samples': completed}
    return item


def shape_rows(db, rows, restaurant_id=None):
    """Shape a page of reservation rows, loading per-venue guest stats once."""
    rows = list(rows)
    venues = {restaurant_id} if restaurant_id else {r['restaurant_id'] for r in rows}
    stats = {}
    for rid in venues:
        stats.update({(rid, uid): value for uid, value in store_stats(db, rid).items()})
    out = []
    for row in rows:
        local_stats = {uid: value for (rid, uid), value in stats.items() if rid == row['restaurant_id']}
        item = shape_reservation(row, local_stats)
        out.append(item)
    return out


def reservation_row(db, rid):
    return db.execute(RESERVATION_SELECT + 'WHERE r.id=?', (rid,)).fetchone()


def guarded_reservation(db, rid, user):
    """Fetch a reservation the caller may see, or raise 403/404."""
    row = reservation_row(db, rid)
    require(row, 404, 'Reservation not found')
    if user['role'] == 'manager':
        require(user.get('restaurant_id') and user['restaurant_id'] == row['restaurant_id'], 403, 'Restaurant access denied')
    else:
        require(row['user_id'] == user['id'], 403, 'Access denied')
    return row


def dispatched_action(row, kind, fact, advice, label, status):
    return {'kind': kind, 'reservation_id': row['id'], 'start_at': row['start_at'], 'end_at': row['end_at'],
            'table': row['label'], 'guest': row['guest']['name'], 'fact': fact, 'advice': advice,
            'action': {'label': label, 'status': status}}


def build_actions(rows, offset_min=0):
    """Ordered to-do list for the current shift, computed from reservation rows.

    Stored times are UTC, so the time a manager reads ("12:00") is shifted onto the
    venue clock. A booking already confirmed is not a task any more; it moves to the
    collapsed "handled" list that `/api/actions` returns separately.
    """
    stamp = now()
    shift = dt.timedelta(minutes=offset_min)
    late, unresolved, imminent, flagged, large = [], [], [], [], []
    for row in rows:
        guest = row['guest']
        start, end = dt.datetime.fromisoformat(row['start_at']), dt.datetime.fromisoformat(row['end_at'])
        when = (start + shift).strftime('%H:%M')
        if row['status'] != 'booked' or row['confirmed_at']:
            continue
        if end <= stamp:
            minutes = int((stamp - end).total_seconds() // 60)
            unresolved.append(dispatched_action(row, 'unresolved', f'{when} · {row["label"]} · {row["party_size"]} guests · ended {minutes} min ago',
                                                'Record the outcome so the guest history stays accurate.', 'Record outcome', 'menu'))
        elif start <= stamp - dt.timedelta(minutes=LATE_GRACE_MIN):
            minutes = int((stamp - start).total_seconds() // 60)
            late.append(dispatched_action(row, 'late', f'{when} · {row["label"]} · {row["party_size"]} guests · {minutes} min past start',
                                          'Call the guest, then seat or mark as a no-show.', 'Mark seated', 'attended'))
        elif start <= stamp + dt.timedelta(minutes=IMMINENT_MIN):
            imminent.append(dispatched_action(row, 'imminent', f'{when} · {row["label"]} · {row["party_size"]} guests · starts within an hour',
                                              'Check notes and the table setup before they arrive.', 'Open booking', 'open'))
        elif guest['flagged']:
            flagged.append(dispatched_action(row, 'flagged', f'{when} · {guest["name"]} · {guest["no_shows"]} of {guest["completed"]} completed bookings were no-shows',
                                             'Call to confirm, then mark it confirmed. The table stays held.', 'Mark confirmed', 'confirmed'))
        elif row['party_size'] >= 7 or row['note']:
            reason = 'large party' if row['party_size'] >= 7 else 'has a note'
            large.append(dispatched_action(row, 'large', f'{when} · {row["label"]} · {row["party_size"]} guests · {reason}',
                                           'Confirm table setup and any pre-orders.', 'Open booking', 'open'))
    return late + unresolved + imminent + flagged + large


def handled_today(rows):
    """Bookings that need no further action today: confirmed, cancelled, or recorded."""
    done = [{'id': row['id'], 'guest': row['guest']['name'], 'table': row['label'], 'party_size': row['party_size'],
             'start_at': row['start_at'], 'end_at': row['end_at'], 'status': row['status'],
             'confirmed_at': row['confirmed_at']}
            for row in rows if row['status'] != 'booked' or row['confirmed_at']]
    done.sort(key=lambda item: (item['confirmed_at'] or item['start_at']), reverse=True)
    return done


def dispatch(path, method, data, user, db):
    if path == '/api/me':
        return {'user': user}
    require(user, 401, 'Please sign in')
    uid = user['id']
    manager = user['role'] == 'manager'
    restaurant = user.get('restaurant_id')
    parts = [p for p in path.strip('/').split('/')][1:]  # drop 'api'

    def own_restaurant(value):
        require(restaurant and value == restaurant, 403, 'Restaurant access denied')

    if parts == ['restaurants']:
        like = tuple(['%' + str(data.get('q', '')) + '%'] * 3)
        if manager:
            # Managers only ever see the single restaurant they belong to.
            require(restaurant, 403, 'No restaurant assigned')
            rows = [dict(r) for r in db.execute('SELECT * FROM restaurants WHERE id=? AND (name LIKE ? OR cuisine LIKE ? OR location LIKE ?)', (restaurant,) + like)]
            team = [r['name'] for r in db.execute('SELECT name FROM users WHERE restaurant_id=? ORDER BY name', (restaurant,))]
            for row in rows:
                row['managers'] = team
        else:
            rows = [dict(r) for r in db.execute('SELECT * FROM restaurants WHERE name LIKE ? OR cuisine LIKE ? OR location LIKE ? ORDER BY name', like)]
        return {'restaurants': rows}

    if len(parts) == 2 and parts[0] == 'restaurants' and method == 'GET':
        rid = int(parts[1])
        if manager:
            own_restaurant(rid)
        row = db.execute('SELECT * FROM restaurants WHERE id=?', (rid,)).fetchone()
        require(row, 404, 'Restaurant not found')
        venue = dict(row)
        venue['managers'] = [r['name'] for r in db.execute('SELECT name FROM users WHERE restaurant_id=? ORDER BY name', (rid,))]
        periods = periods_of(db, rid)
        day_q = data.get('date') or local_today(db, rid).isoformat()
        try:
            day = dt.date.fromisoformat(str(day_q))
        except ValueError:
            raise APIError(400, 'Invalid date')
        party = int(data.get('party_size', 2))
        require(1 <= party <= 20, 400, 'Invalid party size')
        durations = venue_durations(db, rid)
        require(durations, 409, 'This restaurant has no sittings configured')
        default = DEFAULT_DURATION if DEFAULT_DURATION in durations else durations[0]
        try:
            duration = int(data.get('duration') or default)
        except (TypeError, ValueError):
            raise APIError(400, 'Invalid duration')
        require_duration(db, rid, duration)
        slot_limit = max(1, min(int(data.get('slot_limit') or 6), 24))
        wanted = str(data.get('period') or '') or None
        grid = day_grid(db, rid, day, party, duration)
        slots = [slot for slot in grid
                 if slot['status'] == 'open' and (not wanted or slot['meal'] == wanted)]
        return {'restaurant': venue, 'service_periods': periods, 'date': day.isoformat(),
                'durations': durations, 'duration': duration, 'slot_interval_min': venue_grid(db, rid),
                'slots': slots[:slot_limit], 'grid': grid}

    if parts == ['tables'] and method == 'POST':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        # The restaurant comes from the session; a mismatching client value is rejected.
        require(int(data.get('restaurant_id', restaurant)) == restaurant, 403, 'Restaurant access denied')
        cap = int(data['capacity'])
        label = str(data['label']).strip()
        require(1 <= cap <= 20 and 1 <= len(label) <= 30, 400, 'Invalid table details')
        db.execute('INSERT INTO dining_tables(restaurant_id,label,capacity) VALUES(?,?,?)', (restaurant, label, cap))
        return {'ok': True}

    if len(parts) == 2 and parts[0] == 'tables' and method == 'PATCH':
        require(manager, 403, 'Manager access required')
        row = db.execute('SELECT * FROM dining_tables WHERE id=?', (int(parts[1]),)).fetchone()
        require(row, 404, 'Table not found')
        own_restaurant(row['restaurant_id'])
        if 'capacity' in data:
            cap = int(data['capacity'])
            require(1 <= cap <= 20, 400, 'Invalid capacity')
            db.execute('UPDATE dining_tables SET capacity=? WHERE id=?', (cap, row['id']))
        if 'active' in data:
            active = 1 if data['active'] else 0
            if not active:
                busy = db.execute("SELECT COUNT(*) FROM reservations WHERE table_id=? AND status='booked' AND start_at>?", (row['id'], now().isoformat(timespec='minutes'))).fetchone()[0]
                require(not busy, 409, f'{busy} upcoming booking(s) still use this table')
            db.execute('UPDATE dining_tables SET active=? WHERE id=?', (active, row['id']))
        if 'label' in data:
            label = str(data['label']).strip()
            require(1 <= len(label) <= 30, 400, 'Invalid table label')
            db.execute('UPDATE dining_tables SET label=? WHERE id=?', (label, row['id']))
        return {'ok': True}

    if parts == ['availability']:
        start, end, party, minutes = interval(data)
        requested = int(data['restaurant_id'])
        if manager:
            own_restaurant(requested)
        require_duration(db, requested, minutes)
        period = service_period_for(db, requested, start, end)
        tables = [] if not period else [dict(r) for r in free_tables(db, requested, start, end, party)]
        result = {'tables': tables, 'open': bool(period), 'service': period['label'] if period else None, 'duration': minutes}
        if not period:
            day = to_local(start, offset_of(db, requested)).date()
            result['next_slots'] = day_slots(db, requested, day, party, minutes)
            if not result['next_slots']:
                result['next_slots'] = day_slots(db, requested, day + dt.timedelta(days=1), party, minutes)
        if data.get('nearby'):
            off = offset_of(db, requested)
            wanted_at = to_local(start, off)
            day = wanted_at.date()
            nearby, seen = [], {start}

            def add_nearby(slot):
                if slot in seen or len(nearby) >= 3:
                    return
                seen.add(slot)
                nearby.append({'start_at': slot, 'label': to_local(slot, off).strftime('%a %H:%M')})

            # Closest free times on the same day first, so a sold-out 19:00 suggests
            # 19:30 rather than the first lunch sitting of the day.
            same_day = []
            for slot in day_slots(db, requested, day, party, minutes, limit=24):
                gap = abs((to_local(slot, off) - wanted_at).total_seconds()) / 60
                same_day.append((gap, slot))
            for _, slot in sorted(same_day):
                add_nearby(slot)
            # Only when that day has nothing left to offer do other dates follow.
            for shift in (1, -1):
                if len(nearby) >= 3:
                    break
                for slot in day_slots(db, requested, day + dt.timedelta(days=shift), party, minutes, limit=3):
                    add_nearby(slot)
            result['nearby'] = nearby
        return result

    if parts == ['availability', 'summary']:
        party = int(data.get('party_size', 2))
        require(1 <= party <= 20, 400, 'Invalid party size')
        period = str(data.get('period') or '') or None
        try:
            wanted_duration = int(data['duration']) if data.get('duration') else None
        except (TypeError, ValueError):
            raise APIError(400, 'Invalid duration')
        day_q = data.get('date')
        if day_q:
            try:
                day = dt.date.fromisoformat(str(day_q))
            except ValueError:
                raise APIError(400, 'Invalid date')
        out = []
        for venue in db.execute('SELECT id FROM restaurants ORDER BY id'):
            rid = venue['id']
            if manager and rid != restaurant:
                continue
            durations = venue_durations(db, rid)
            require(durations, 409, 'This restaurant has no sittings configured')
            minutes = wanted_duration or (DEFAULT_DURATION if DEFAULT_DURATION in durations else durations[0])
            require_duration(db, rid, minutes)
            # No date given: each venue means "its own today", not the server's.
            local_day = day if day_q else local_today(db, rid)
            off = offset_of(db, rid)
            slots = day_slots(db, rid, local_day, party, minutes, limit=1, label=period)
            label = None if not slots else to_local(slots[0], off).strftime('%H:%M')
            out.append({'id': rid, 'date': local_day.isoformat(), 'status': 'available' if label else 'full',
                        'next_slot': slots[0] if slots else None, 'next_label': label, 'period': period,
                        'duration': minutes})
        return {'date': day.isoformat() if day_q else None, 'period': period, 'restaurants': out}

    if parts == ['reservations'] and method == 'POST':
        require(not manager, 403, 'Use a customer account to book')
        start, end, party, minutes = interval(data)
        db.execute('BEGIN IMMEDIATE')
        try:
            table = int(data['table_id'])
            row = db.execute('SELECT t.*,s.id restaurant FROM dining_tables t JOIN restaurants s ON s.id=t.restaurant_id WHERE t.id=?', (table,)).fetchone()
            require(row, 404, 'Table not found')
            require(row['active'], 409, 'Table is not available')
            require(party <= row['capacity'], 409, 'Table capacity exceeded')
            require_duration(db, row['restaurant'], minutes)
            require(service_period_for(db, row['restaurant'], start, end), 409, 'The restaurant is closed at that time')
            # `status<>'cancelled'` is equivalent to the three live/completed
            # statuses and avoids an SQLite 3.38 (Python 3.11) planner bug:
            # an IN list followed by a range on the covering overlap index can
            # report a free table as taken once ANALYZE has run.
            busy = db.execute("SELECT COUNT(*) FROM reservations WHERE table_id=? AND status<>'cancelled' AND start_at<? AND end_at>?", (table, end, start)).fetchone()[0]
            require(not busy, 409, 'Table already booked')
            note = str(data.get('note') or '').strip()[:200] or None
            rid = db.execute('INSERT INTO reservations(user_id,table_id,restaurant_id,start_at,end_at,party_size,note) VALUES(?,?,?,?,?,?,?)', (uid, table, row['restaurant'], start, end, party, note)).lastrowid
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {'id': rid}

    if parts == ['reservations'] and method == 'GET':
        require(not manager or restaurant, 403, 'No restaurant assigned')
        clauses, args, order_args = [], [], []
        order = 'r.start_at DESC'
        day_q = str(data.get('date') or '').strip()
        if day_q:
            try:
                booking_day = dt.date.fromisoformat(day_q)
            except ValueError:
                raise APIError(400, 'Invalid date')
            # The date is the venue's wall-clock day, not the server's UTC day.
            clauses.append("date(r.start_at, (s.utc_offset_min || ' minutes'))=?")
            args.append(booking_day.isoformat())
        if manager:
            scope = str(data.get('scope') or 'all')
            require(scope in ('all', 'upcoming', 'past'), 400, 'Invalid scope')
            status = str(data.get('status') or '')
            require(not status or status in ('booked', 'attended', 'no_show', 'cancelled'), 400, 'Invalid status')
            clauses.append('r.restaurant_id=?')
            args.append(restaurant)
            if data.get('table_id'):
                clauses.append('t.id=?')
                args.append(int(data['table_id']))
            stamp = now().isoformat(timespec='minutes')
            if scope == 'upcoming':
                clauses.append('r.start_at>=?')
                args.append(stamp)
            elif scope == 'past':
                clauses.append('r.start_at<?')
                args.append(stamp)
            if status:
                clauses.append('r.status=?')
                args.append(status)
            if scope == 'upcoming' or (day_q and scope == 'all'):
                order = 'r.start_at ASC'
            elif scope == 'all':
                # Upcoming first (soonest at the top), then history newest first.
                order = '(r.start_at<?) ASC, CASE WHEN r.start_at>=? THEN r.start_at END ASC, r.start_at DESC'
                order_args.extend([stamp, stamp])
        else:
            clauses.append('r.user_id=?')
            args.append(uid)
            search = str(data.get('q') or '').strip()[:80]
            if search:
                # Match the restaurant's name, cuisine or area; the customer's own
                # bookings are already narrowed by user_id.
                clauses.append("instr(lower(s.name || ' ' || s.cuisine || ' ' || s.location), ?) > 0")
                args.append(search.lower())
        where = ' WHERE ' + ' AND '.join(clauses)
        total = db.execute('SELECT COUNT(*) FROM reservations r JOIN dining_tables t ON t.id=r.table_id '
                           'JOIN restaurants s ON s.id=r.restaurant_id' + where, args).fetchone()[0]
        limit = max(1, min(int(data.get('limit') or 200), 500))
        offset = max(0, int(data.get('offset') or 0))
        rows = db.execute(RESERVATION_SELECT + where + ' ORDER BY ' + order + ' LIMIT ? OFFSET ?', args + order_args + [limit, offset])
        return {'reservations': shape_rows(db, rows, restaurant if manager else None), 'total': total, 'limit': limit, 'offset': offset}

    if len(parts) == 2 and parts[0] == 'reservations' and method == 'GET':
        row = guarded_reservation(db, int(parts[1]), user)
        item = shape_rows(db, [row])[0]
        item['attendance'] = [dict(r) for r in db.execute('SELECT outcome,recorded_at FROM attendance_records WHERE reservation_id=?', (row['id'],))]
        return {'reservation': item}

    if len(parts) == 2 and parts[0] == 'reservations' and method == 'PATCH':
        row = guarded_reservation(db, int(parts[1]), user)
        require(row['status'] == 'booked', 409, 'Booking already finalized')
        if 'confirmed' in data:
            require(manager, 403, 'Manager access required')
            if data['confirmed']:
                require(row['start_at'] > now().isoformat(timespec='minutes'), 409, 'This booking has already started')
                db.execute('UPDATE reservations SET confirmed_at=?,confirmed_by=? WHERE id=?',
                           (now().isoformat(timespec='minutes'), uid, row['id']))
            else:
                db.execute('UPDATE reservations SET confirmed_at=NULL,confirmed_by=NULL WHERE id=?', (row['id'],))
        if 'note' in data:
            note = str(data['note'] or '').strip()[:200] or None
            db.execute('UPDATE reservations SET note=? WHERE id=?', (note, row['id']))
        fresh = db.execute('SELECT confirmed_at FROM reservations WHERE id=?', (row['id'],)).fetchone()
        return {'ok': True, 'confirmed': bool(fresh[0]), 'confirmed_at': fresh[0]}

    if parts[-1:] == ['reschedule'] and len(parts) == 3 and parts[0] == 'reservations' and method == 'POST':
        row = db.execute('SELECT * FROM reservations WHERE id=?', (int(parts[1]),)).fetchone()
        require(row, 404, 'Reservation not found')
        if not manager:
            require(row['user_id'] == uid, 403, 'Access denied')
        else:
            own_restaurant(row['restaurant_id'])
        require(row['status'] == 'booked', 409, 'Booking already finalized')
        require(row['start_at'] > now().isoformat(timespec='minutes'), 409, 'Booking has already started')
        current = int((dt.datetime.fromisoformat(row['end_at']) - dt.datetime.fromisoformat(row['start_at'])).total_seconds() // 60)
        start, end, party, minutes = interval(dict(data, duration=data.get('duration', current),
                                                   party_size=data.get('party_size', row['party_size'])))
        table = int(data.get('table_id') or row['table_id'])
        target = db.execute('SELECT * FROM dining_tables WHERE id=? AND restaurant_id=?', (table, row['restaurant_id'])).fetchone()
        require(target and target['active'], 404, 'Table not found')
        require(party <= target['capacity'], 409, 'Table capacity exceeded')
        require_duration(db, row['restaurant_id'], minutes)
        require(service_period_for(db, row['restaurant_id'], start, end), 409, 'The restaurant is closed at that time')
        db.execute('BEGIN IMMEDIATE')
        try:
            # Same SQLite 3.38 planner workaround as the insert path above.
            busy = db.execute("SELECT COUNT(*) FROM reservations WHERE id<>? AND table_id=? AND status<>'cancelled' AND start_at<? AND end_at>?", (row['id'], table, end, start)).fetchone()[0]
            require(not busy, 409, 'Table already booked')
            # A confirmation was for the old time; the guest has to agree to the new one.
            db.execute('UPDATE reservations SET start_at=?,end_at=?,table_id=?,party_size=?,confirmed_at=NULL,confirmed_by=NULL WHERE id=?',
                       (start, end, table, party, row['id']))
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {'ok': True}

    if parts == ['status'] and method == 'POST':
        db.execute('BEGIN IMMEDIATE')
        try:
            row = db.execute('SELECT * FROM reservations WHERE id=?', (int(data['id']),)).fetchone()
            require(row, 404, 'Reservation not found')
            status = data['status']
            require(row['status'] == 'booked', 409, 'Reservation already finalized')
            stamp = now().isoformat(timespec='minutes')
            if status == 'cancelled':
                require(row['user_id'] == uid or (manager and row['restaurant_id'] == restaurant), 403, 'Access denied')
                require(row['start_at'] > stamp, 409, 'Booking has already started')
            else:
                require(manager and row['restaurant_id'] == restaurant, 403, 'Manager access required')
                require(status in ('attended', 'no_show'), 400, 'Invalid attendance status')
                cutoff = row['end_at'] if status == 'no_show' else row['start_at']
                require(cutoff <= stamp, 409, 'Too early to record this outcome')
                db.execute('INSERT INTO attendance_records(reservation_id,outcome,recorded_by,recorded_at) VALUES(?,?,?,?)', (row['id'], status, uid, stamp))
            db.execute('UPDATE reservations SET status=? WHERE id=?', (status, row['id']))
            refresh_risk(db, row['user_id'])
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {'ok': True}

    if parts == ['timeline'] and method == 'GET':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        day_q = data.get('date') or local_today(db, restaurant).isoformat()
        try:
            day = dt.date.fromisoformat(str(day_q))
        except ValueError:
            raise APIError(400, 'Invalid date')
        off = offset_of(db, restaurant)
        day_start = to_utc(dt.datetime.combine(day, dt.time(0, 0)), off).isoformat(timespec='minutes')
        day_end = to_utc(dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0, 0)), off).isoformat(timespec='minutes')
        rows = db.execute(RESERVATION_SELECT + "WHERE r.restaurant_id=? AND r.status!='cancelled' AND r.start_at<? AND r.end_at>? ORDER BY r.start_at",
                          (restaurant, day_end, day_start)).fetchall()
        bookings = []
        for item in shape_rows(db, rows, restaurant):
            item['start_local'] = to_local(item['start_at'], off).strftime('%H:%M')
            item['end_local'] = to_local(item['end_at'], off).strftime('%H:%M')
            bookings.append(item)
        conflicts, tight = [], []
        for i, a in enumerate(bookings):
            for b in bookings[i + 1:]:
                if a['table_id'] != b['table_id']:
                    continue
                if a['start_at'] < b['end_at'] and a['end_at'] > b['start_at']:
                    conflicts.append([a['id'], b['id']])
                    continue
                gap = (dt.datetime.fromisoformat(b['start_at']) - dt.datetime.fromisoformat(a['end_at'])).total_seconds() / 60
                if gap < TURN_MIN:
                    tight.append([a['id'], b['id'], int(gap)])
        periods = [dict(r) for r in db.execute('SELECT weekday,label,open_min,close_min FROM service_periods WHERE restaurant_id=? AND weekday=? ORDER BY open_min', (restaurant, day.weekday()))]
        tables = [dict(r) for r in db.execute('SELECT id,label,capacity,active FROM dining_tables WHERE restaurant_id=? ORDER BY label', (restaurant,))]
        return {'date': day.isoformat(), 'offset_min': off, 'periods': periods, 'tables': tables,
                'bookings': bookings, 'conflicts': conflicts, 'tight': tight, 'now': now().isoformat(timespec='minutes')}

    if parts == ['actions'] and method == 'GET':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        off = offset_of(db, restaurant)
        today = local_today(db, restaurant)
        day_start = to_utc(dt.datetime.combine(today, dt.time(0, 0)), off).isoformat(timespec='minutes')
        day_end = to_utc(dt.datetime.combine(today + dt.timedelta(days=1), dt.time(0, 0)), off).isoformat(timespec='minutes')
        rows = shape_rows(db, db.execute(RESERVATION_SELECT + 'WHERE r.restaurant_id=? AND r.start_at<? AND r.end_at>? ORDER BY r.start_at',
                                         (restaurant, day_end, day_start)), restaurant)
        return {'date': today.isoformat(), 'actions': build_actions(rows, off), 'done': handled_today(rows)}

    if parts == ['insights'] and method == 'GET':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        off = offset_of(db, restaurant)
        today = local_today(db, restaurant)
        first, last = insight_window(data, today)
        days = (last - first).days + 1
        window_start = to_utc(dt.datetime.combine(first, dt.time(0, 0)), off).isoformat(timespec='minutes')
        window_end = to_utc(dt.datetime.combine(last + dt.timedelta(days=1), dt.time(0, 0)), off).isoformat(timespec='minutes')
        rows = db.execute("SELECT start_at,status,party_size,source FROM reservations "
                          "WHERE restaurant_id=? AND start_at>=? AND start_at<?", (restaurant, window_start, window_end)).fetchall()
        # Every day in the window is a point on the line, even when nothing was booked.
        series = {(first + dt.timedelta(days=index)).isoformat():
                  {'date': (first + dt.timedelta(days=index)).isoformat(), 'bookings': 0, 'attended': 0, 'no_shows': 0, 'guests': 0}
                  for index in range(days)}
        totals = {'bookings': 0, 'guests': 0, 'attended': 0, 'no_shows': 0, 'cancelled': 0, 'completed': 0}
        sources = {}
        bands = [{'band': '1-2', 'low': 1, 'high': 2}, {'band': '3-4', 'low': 3, 'high': 4},
                 {'band': '5-6', 'low': 5, 'high': 6}, {'band': '7+', 'low': 7, 'high': 20}]
        for band in bands:
            band.update({'bookings': 0, 'completed': 0, 'no_shows': 0})
        for row in rows:
            day = to_local(row['start_at'], off).date().isoformat()
            slot = series.setdefault(day, {'date': day, 'bookings': 0, 'attended': 0, 'no_shows': 0, 'guests': 0})
            slot['bookings'] += 1
            slot['guests'] += row['party_size']
            totals['bookings'] += 1
            totals['guests'] += row['party_size']
            sources[row['source']] = sources.get(row['source'], 0) + 1
            completed = row['status'] in ('attended', 'no_show')
            if row['status'] == 'no_show':
                slot['no_shows'] += 1
                totals['no_shows'] += 1
            elif row['status'] == 'attended':
                slot['attended'] += 1
                totals['attended'] += 1
            elif row['status'] == 'cancelled':
                totals['cancelled'] += 1
            for band in bands:
                if band['low'] <= row['party_size'] <= band['high']:
                    band['bookings'] += 1
                    if completed:
                        band['completed'] += 1
                    if row['status'] == 'no_show':
                        band['no_shows'] += 1
        totals['completed'] = totals['attended'] + totals['no_shows']
        totals['no_show_rate'] = totals['no_shows'] / totals['completed'] if totals['completed'] else None
        totals['cancel_rate'] = totals['cancelled'] / totals['bookings'] if totals['bookings'] else None
        for band in bands:
            band['rate'] = band['no_shows'] / band['completed'] if band['completed'] else None
        return {'days': days, 'from': first.isoformat(), 'to': last.isoformat(),
                'series': [series[key] for key in sorted(series)], 'totals': totals,
                'sources': [{'source': key, 'count': value,
                             'share': value / totals['bookings'] if totals['bookings'] else 0}
                            for key, value in sorted(sources.items())],
                'party_bands': bands, 'rule': guest_rule()}

    if parts == ['me', 'records'] and method == 'GET':
        # Same rule the manager sees, but per venue: a diner can check exactly what
        # each restaurant would be told, and the totals are the sum of those windows.
        venues = []
        for row in db.execute(
                "SELECT x.restaurant_id,s.name,COUNT(*) completed,SUM(x.no_show) no_shows FROM ("
                " SELECT h.restaurant_id,(h.status='no_show') no_show,"
                " ROW_NUMBER() OVER (PARTITION BY h.restaurant_id ORDER BY h.start_at DESC,h.id DESC) rn"
                " FROM reservations h"
                " WHERE h.user_id=? AND h.status IN ('attended','no_show')) x"
                " JOIN restaurants s ON s.id=x.restaurant_id WHERE x.rn<=20"
                " GROUP BY x.restaurant_id ORDER BY s.name", (uid,)).fetchall():
            venues.append({'restaurant_id': row['restaurant_id'], 'name': row['name'],
                           'completed': row['completed'], 'no_shows': row['no_shows'],
                           'flagged': is_flagged(row['completed'], row['no_shows'])})
        profile = db.execute('SELECT updated_at FROM risk_profiles WHERE user_id=?', (uid,)).fetchone()
        completed = sum(v['completed'] for v in venues)
        no_shows = sum(v['no_shows'] for v in venues)
        return {'completed': completed, 'no_shows': no_shows, 'flagged': any(v['flagged'] for v in venues),
                'updated_at': profile['updated_at'] if profile else None, 'venues': venues, 'rule': guest_rule(),
                'history': [
                    {'start_at': r['start_at'], 'status': r['status'], 'restaurant': r['restaurant']}
                    for r in db.execute("SELECT r.start_at,r.status,s.name restaurant FROM reservations r JOIN restaurants s ON s.id=r.restaurant_id WHERE r.user_id=? AND r.status IN ('attended','no_show') ORDER BY r.start_at DESC LIMIT 20", (uid,))]}

    if parts == ['waitlist'] and method == 'GET':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        rows = [dict(r) for r in db.execute(
            'SELECT w.*,u.name guest FROM waitlist_requests w JOIN users u ON u.id=w.user_id WHERE w.restaurant_id=? AND w.status IN (\'active\',\'notified\') ORDER BY w.date,w.from_min', (restaurant,))]
        return {'requests': rows}

    if parts == ['waitlist'] and method == 'POST':
        require(not manager, 403, 'Use a customer account')
        rid = int(data['restaurant_id'])
        require(db.execute('SELECT 1 FROM restaurants WHERE id=?', (rid,)).fetchone(), 404, 'Restaurant not found')
        try:
            day = dt.date.fromisoformat(str(data['date']))
            from_min, to_min = int(data['from_min']), int(data['to_min'])
        except (KeyError, ValueError, TypeError):
            raise APIError(400, 'Invalid waitlist request')
        party = int(data.get('party_size', 2))
        require(0 <= from_min < to_min <= 1440 and 1 <= party <= 20, 400, 'Invalid waitlist request')
        wid = db.execute('INSERT INTO waitlist_requests(user_id,restaurant_id,date,from_min,to_min,party_size,note,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
                         (uid, rid, day.isoformat(), from_min, to_min, party, str(data.get('note') or '').strip()[:200] or None, 'active', now().isoformat(timespec='minutes'))).lastrowid
        return {'id': wid, 'note': 'We will let you know if a table opens. This does not hold a table.'}

    if len(parts) == 3 and parts[0] == 'waitlist' and parts[2] == 'notify' and method == 'POST':
        require(manager, 403, 'Manager access required')
        row = db.execute('SELECT * FROM waitlist_requests WHERE id=?', (int(parts[1]),)).fetchone()
        require(row, 404, 'Request not found')
        own_restaurant(row['restaurant_id'])
        require(row['status'] == 'active', 409, 'Already notified')
        db.execute("UPDATE waitlist_requests SET status='notified' WHERE id=?", (row['id'],))
        return {'ok': True}

    if parts == ['settings'] and method == 'PATCH':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        if 'slot_interval_min' in data:
            try:
                grid = int(data['slot_interval_min'])
            except (TypeError, ValueError):
                raise APIError(400, 'Invalid booking grid')
            require(grid in GRIDS, 400, 'The booking grid must be 15, 30, 45, 60, 90 or 120 minutes')
            db.execute('UPDATE restaurants SET slot_interval_min=? WHERE id=?', (grid, restaurant))
        if 'durations' in data:
            try:
                values = sorted({int(value) for value in data['durations']})
            except (TypeError, ValueError):
                raise APIError(400, 'Invalid sittings')
            require(values and set(values) <= set(DURATIONS), 400,
                    'Sittings must be ' + ', '.join(str(value) for value in DURATIONS) + ' minutes')
            db.execute('BEGIN IMMEDIATE')
            try:
                db.execute('DELETE FROM venue_durations WHERE restaurant_id=?', (restaurant,))
                for value in values:
                    db.execute('INSERT INTO venue_durations(restaurant_id,minutes) VALUES(?,?)', (restaurant, value))
                db.commit()
            except BaseException:
                db.rollback()
                raise
        return {'ok': True, 'slot_interval_min': venue_grid(db, restaurant), 'durations': venue_durations(db, restaurant)}

    if parts == ['service-periods'] and method == 'POST':
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        weekday, label, open_min, close_min = period_fields(data)
        db.execute('BEGIN IMMEDIATE')
        try:
            ensure_free_slot(db, restaurant, weekday, label, open_min, close_min)
            period_id = db.execute('INSERT INTO service_periods(restaurant_id,weekday,label,open_min,close_min) VALUES(?,?,?,?,?)',
                                   (restaurant, weekday, label, open_min, close_min)).lastrowid
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {'id': period_id, 'service_periods': periods_of(db, restaurant)}

    if len(parts) == 2 and parts[0] == 'service-periods' and method in ('PATCH', 'DELETE'):
        require(manager, 403, 'Manager access required')
        row = db.execute('SELECT * FROM service_periods WHERE id=?', (int(parts[1]),)).fetchone()
        require(row, 404, 'Service period not found')
        own_restaurant(row['restaurant_id'])
        merged = dict(row)
        merged.update({key: data[key] for key in ('weekday', 'label', 'open_min', 'close_min') if key in data})
        db.execute('BEGIN IMMEDIATE')
        try:
            if method == 'DELETE':
                db.execute('DELETE FROM service_periods WHERE id=?', (row['id'],))
            else:
                weekday, label, open_min, close_min = period_fields(merged)
                ensure_free_slot(db, row['restaurant_id'], weekday, label, open_min, close_min, exclude=row['id'])
                db.execute('UPDATE service_periods SET weekday=?,label=?,open_min=?,close_min=? WHERE id=?',
                           (weekday, label, open_min, close_min, row['id']))
            # Shortening or closing a service must not strand a table that is already sold.
            stranded = bookings_out_of_hours(db, row['restaurant_id'])
            require(not stranded, 409, f'{stranded} upcoming booking(s) would fall outside these hours. Move them first.')
            db.commit()
        except BaseException:
            db.rollback()
            raise
        return {'ok': True, 'service_periods': periods_of(db, row['restaurant_id'])}

    if parts == ['dashboard']:
        require(manager, 403, 'Manager access required')
        require(restaurant, 403, 'No restaurant assigned')
        stamp = now().isoformat(timespec='minutes')
        row = db.execute("SELECT COUNT(*) bookings,COALESCE(SUM(party_size),0) guests FROM reservations WHERE restaurant_id=? AND status='booked' AND start_at>=?", (restaurant, stamp)).fetchone()
        result = dict(row)
        # Distinct people: avoid counting repeated bookings as separate customers.
        guests = db.execute("SELECT DISTINCT user_id FROM reservations WHERE restaurant_id=? AND status='booked' AND start_at>=?", (restaurant, stamp)).fetchall()
        stats = store_stats(db, restaurant)
        flagged_people = [r['user_id'] for r in guests if is_flagged(*stats.get(r['user_id'], (0, 0)))]
        result['customers'] = len(guests)
        result['flagged_customers'] = len(flagged_people)
        result['flagged_ratio'] = result['flagged_customers'] / result['customers'] if result['customers'] else 0
        result['restaurant'] = dict(db.execute('SELECT id,name,address,phone,price_level,utc_offset_min,slot_interval_min FROM restaurants WHERE id=?', (restaurant,)).fetchone())
        result['durations'] = venue_durations(db, restaurant)
        result['service_periods'] = periods_of(db, restaurant)
        result['managers'] = [r['name'] for r in db.execute('SELECT name FROM users WHERE restaurant_id=? ORDER BY name', (restaurant,))]
        result['tables'] = [dict(r) for r in db.execute('SELECT id,label,capacity,active FROM dining_tables WHERE restaurant_id=? ORDER BY label', (restaurant,))]
        off = offset_of(db, restaurant)
        today = local_today(db, restaurant)
        day_start = to_utc(dt.datetime.combine(today, dt.time(0, 0)), off).isoformat(timespec='minutes')
        day_end = to_utc(dt.datetime.combine(today + dt.timedelta(days=1), dt.time(0, 0)), off).isoformat(timespec='minutes')
        # The whole day, not only what is still ahead: a booking recorded an hour ago
        # is still part of today's trade. Counting only `booked` rows made the KPI
        # fall to zero as the shift went on, contradicting the timeline and
        # "Handled today" on the same screen.
        day_rows = shape_rows(db, db.execute(
            RESERVATION_SELECT + "WHERE r.restaurant_id=? AND r.status!='cancelled' AND r.start_at<? AND r.end_at>? ORDER BY r.start_at",
            (restaurant, day_end, day_start)), restaurant)
        remaining = [r for r in day_rows if r['status'] == 'booked' and r['start_at'] >= stamp]
        seated = [r for r in day_rows if r['start_at'] <= stamp < r['end_at']]
        seats_total = db.execute('SELECT COALESCE(SUM(capacity),0) FROM dining_tables WHERE restaurant_id=? AND active=1', (restaurant,)).fetchone()[0]
        periods = [dict(r) for r in db.execute('SELECT label,open_min,close_min FROM service_periods WHERE restaurant_id=? AND weekday=? ORDER BY open_min', (restaurant, today.weekday()))]
        result['today'] = {'date': today.isoformat(), 'offset_min': off,
                           'bookings': len(day_rows),
                           'guests': sum(r['party_size'] for r in day_rows),
                           'remaining_bookings': len(remaining),
                           'remaining_guests': sum(r['party_size'] for r in remaining),
                           'seats_total': seats_total,
                           'seats_used': sum(r['party_size'] for r in seated),
                           'pending': len(build_actions(day_rows, off)),
                           'periods': periods}
        result['rule'] = guest_rule()
        return result

    raise APIError(404, 'Endpoint not found')


def application(env, start_response):
    from urllib.parse import parse_qs
    headers = [('Content-Type', 'application/json; charset=utf-8'), ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')]
    status = 200
    db = None
    try:
        path, method = env['PATH_INFO'], env['REQUEST_METHOD']
        if not path.startswith('/api/'):
            require(method == 'GET', 405, 'Method not allowed')
            require(path in STATIC_FILES, 404, 'Not found')
            name, mime = STATIC_FILES[path]
            body = (ROOT / 'static' / name).read_bytes()
            start_response('200 OK', [('Content-Type', mime + '; charset=utf-8'), ('X-Content-Type-Options', 'nosniff')])
            return [body]
        require(method in ('GET', 'POST', 'PATCH', 'DELETE'), 405, 'Method not allowed')
        if method != 'GET':
            require(env.get('HTTP_X_REQUESTED_WITH') == 'TableWise', 403, 'Missing request header')
            size = int(env.get('CONTENT_LENGTH') or 0)
            require(size <= 16384, 413, 'Request too large')
            data = json.loads(env['wsgi.input'].read(size) or b'{}')
            require(isinstance(data, dict), 400, 'Expected JSON object')
        else:
            data = {k: v[0] for k, v in parse_qs(env.get('QUERY_STRING', '')).items()}
        cookies = SimpleCookie()
        cookies.load(env.get('HTTP_COOKIE', ''))
        token = cookies.get('session')
        token = token.value if token else ''
        session = SESSIONS.get(token)
        user = session['user'] if session and session['expires'] > now() else None
        db = connect()
        if path == '/api/login' and method == 'POST':
            row = db.execute('SELECT u.*,r.name restaurant_name FROM users u LEFT JOIN restaurants r ON r.id=u.restaurant_id WHERE u.email=?', (str(data.get('email', '')).lower().strip(),)).fetchone()
            candidate = password(str(data.get('password', '')), row['password'].split(':')[0]) if row else password(str(data.get('password', '')))
            require(row and hmac.compare_digest(candidate, row['password']), 401, 'Invalid email or password')
            user = {k: row[k] for k in ('id', 'name', 'email', 'role', 'restaurant_id', 'restaurant_name')}
            token = secrets.token_urlsafe(32)
            SESSIONS[token] = {'user': user, 'expires': now() + dt.timedelta(hours=8)}
            headers.append(('Set-Cookie', f'session={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age=28800'))
            result = {'user': user}
        elif path == '/api/logout' and method == 'POST':
            SESSIONS.pop(token, None)
            headers.append(('Set-Cookie', 'session=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'))
            result = {'ok': True}
        else:
            result = dispatch(path, method, data, user, db)
        body = json.dumps(result).encode()
    except APIError as exc:
        status = exc.status
        body = json.dumps({'error': exc.message, **exc.extra}).encode()
    except sqlite3.IntegrityError as exc:
        status = 409
        body = json.dumps({'error': str(exc)}).encode()
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        status = 400
        body = b'{"error":"Invalid request"}'
    except Exception:
        import traceback
        traceback.print_exc()
        status = 500
        body = b'{"error":"Internal server error"}'
    finally:
        if db is not None:
            db.close()  # rolls back any incomplete transaction
    from http import HTTPStatus
    start_response(f'{status} {HTTPStatus(status).phrase}', headers)
    return [body]


class ThreadedServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--init', action='store_true')
    parser.add_argument('--profile', choices=('demo', 'story', 'large'), default='demo',
                        help='demo = a year of demo data (default); story = nine scripted rows for a walkthrough; large = synthetic scale test')
    parser.add_argument('--venues', type=int, default=12, help='large profile: number of restaurants')
    parser.add_argument('--customers', type=int, default=500, help='large profile: number of customers')
    parser.add_argument('--days', type=int, default=730, help='large profile: days of history')
    parser.add_argument('--bookings', type=int, default=60000, help='large profile: target reservation count')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    if args.init:
        if Path(DB).exists():
            raise SystemExit('Database exists; move it before reinitializing.')
        if args.profile == 'demo':
            init_db()
            print('Demo database initialized (three venues, a year of bookings).')
        elif args.profile == 'story':
            init_db('story')
            print('Story database initialized (nine scripted rows, one per edge case).')
        else:
            counts = init_large(args.venues, args.customers, args.days, args.bookings)
            print('Large profile initialized: ' + ', '.join(f'{name}={value}' for name, value in counts.items()))
    else:
        if not Path(DB).exists():
            raise SystemExit('Run python app.py --init first.')
        check = connect()
        try:
            version = check.execute('PRAGMA user_version').fetchone()[0]
        finally:
            check.close()
        if version != SCHEMA_VERSION:
            raise SystemExit(f'Database schema is version {version}, expected {SCHEMA_VERSION}. Delete restaurant.db (and any -wal/-shm files) and run python app.py --init again.')
        with make_server('127.0.0.1', args.port, application, server_class=ThreadedServer) as server:
            print(f'TableWise: http://127.0.0.1:{args.port}', flush=True)
            server.serve_forever()
