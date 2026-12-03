"""Deterministic synthetic data for ``python app.py --init --profile large``.

The generator only writes columns the target schema actually has, so the same
random seed produces the same logical rows on the schema *before* and *after*
each optimisation commit. That is what makes the before/after benchmark
comparisons fair: only the schema and query plans change, never the data.

Everything is generated so that it satisfies the schema triggers on its own:
sittings never overlap on a table, always fall inside one service period of the
venue's local weekday, last exactly one of the venue's offered durations, and
never exceed the table's capacity.
"""
import datetime as dt
import random

OFFSET = 480  # every demo venue runs on Hong Kong time
GRID = 30
LUNCH = (690, 870)
DINNER = (1050, 1320)
CLOSED_MONDAY = 'Sora Dining'
TABLE_CAPACITIES = (2, 2, 4, 4, 4, 6, 6, 8, 8, 10, 12, 4)

VENUES = (
    ('Jade & Juniper', 'Modern Chinese', 'Central', "12 Queen's Road Central", '+852 2123 4567', '$$$',
     'Contemporary Cantonese cooking in a quiet dining room above the tram line.'),
    ('Ember Kitchen', 'Contemporary Grill', 'Kowloon', '88 Nathan Road, Tsim Sha Tsui', '+852 2734 5500', '$$',
     'Wood-fired grill, natural wine list and a long marble counter.'),
    ('Sora Dining', 'Japanese', 'Wan Chai', '5 Harbour Road', '+852 2876 9000', '$$$$',
     'Seasonal omakase counter, eight seats per sitting.'),
    ('Maple & Smoke', 'Barbecue', 'Causeway Bay', '18 Yee Wo Street', '+852 2881 7700', '$$',
     'Low-and-slow barbecue with a revolving list of American whiskey.'),
    ('Tidepool', 'Seafood', 'Sai Kung', '9 Chan Man Street', '+852 2792 3311', '$$$',
     'Day-boat seafood, cooked simply, facing the typhoon shelter.'),
    ('Golden Pavilion', 'Cantonese', 'Mong Kok', '61 Fa Yuen Street', '+852 2394 8822', '$$',
     'Classic dim sum in the morning, wok hei and roast meats after six.'),
    ('Verde', 'Vegetarian', 'Sheung Wan', '33 Bonham Strand', '+852 2544 6677', '$$',
     'Vegetable-led small plates, mostly grown in the New Territories.'),
    ('Nordlys', 'Nordic', 'Tsim Sha Tsui', '1 Salisbury Road', '+852 2366 9988', '$$$$',
     'Twelve-course tasting menu built around Scandinavian preservation.'),
    ('Cinnamon Club', 'Indian', 'Jordan', '7 Austin Road', '+852 2311 2244', '$$$',
     'Regional Indian cooking with a tandoor at the centre of the room.'),
    ('Little Hanoi', 'Vietnamese', 'Sham Shui Po', '42 Fuk Wing Street', '+852 2728 5533', '$',
     'Pho from six in the morning, grilled pork and iced coffee all day.'),
    ('Casa Nova', 'Mediterranean', 'Happy Valley', '2 Shan Kwong Road', '+852 2891 4400', '$$$',
     'Wood oven, charcoal grill and a terrace that fills up at sunset.'),
    ('Blue Crane', 'Korean', 'Kwun Tong', '15 Hoi Yuen Road', '+852 2345 1199', '$$',
     'Table-top charcoal, banchan refilled without being asked.'),
)

FIRST_NAMES = (
    'Alex', 'Jamie', 'Taylor', 'Robin', 'Sam', 'Jordan', 'Casey', 'Morgan', 'Riley', 'Avery',
    'Chloe', 'Daniel', 'Elena', 'Felix', 'Grace', 'Henry', 'Iris', 'Jason', 'Karen', 'Leo',
    'Mia', 'Nathan', 'Olivia', 'Peter', 'Queenie', 'Ryan', 'Sophie', 'Tom', 'Uma', 'Victor',
    'Wendy', 'Xavier', 'Yvonne', 'Zoe', 'Adrian', 'Bella', 'Calvin', 'Diana', 'Ethan', 'Fiona',
)
LAST_NAMES = (
    'Chen', 'Wong', 'Lee', 'Chan', 'Patel', 'Lam', 'Ho', 'Ng', 'Cheung', 'Lau',
    'Tsang', 'Yeung', 'Kwok', 'Chow', 'Fung', 'Leung', 'Tam', 'Yip', 'Sze', 'Kwan',
    'Chu', 'Lui', 'Poon', 'Sit', 'Tong', 'Woo', 'Yau', 'Chui', 'Man', 'Siu',
)

NOTES = (
    'Anniversary — a candle on the table please.',
    'Window seat if possible.',
    'Birthday cake in the walk-in.',
    'One guest is vegetarian.',
    'Stroller for a toddler.',
    'Running ten minutes late, please hold the table.',
    'Corporate dinner, one invoice.',
    'Allergic to shellfish.',
)


def columns(db, table):
    """Column names of `table`, so the seed works on every schema revision."""
    return {row[1] for row in db.execute('PRAGMA table_info(%s)' % table)}


def seed_large(db, password, to_utc, refresh_risk, now_utc, venues=12, customers=500, days=730,
               bookings=60000, seed=42):
    """Fill an empty schema with the large profile; returns row counts."""
    rng = random.Random(seed)
    res_cols = columns(db, 'reservations')
    has_venue = 'restaurant_id' in res_cols
    has_created = 'created_at' in res_cols

    # The 500 accounts share one PBKDF2 hash: 500 distinct hashes would add a
    # minute to every --init for data nobody logs into with a different password.
    hashed = password('Demo12345!')
    today = (now_utc + dt.timedelta(minutes=OFFSET)).date()

    venue_ids, manager_of, tables_of = [], {}, {}
    for name, cuisine, location, address, phone, price, description in VENUES[:venues]:
        rid = db.execute(
            'INSERT INTO restaurants(name,cuisine,location,address,phone,price_level,description,utc_offset_min) '
            'VALUES(?,?,?,?,?,?,?,?)', (name, cuisine, location, address, phone, price, description, OFFSET)).lastrowid
        venue_ids.append(rid)
        for minutes in (60, 90, 120):
            db.execute('INSERT INTO venue_durations(restaurant_id,minutes) VALUES(?,?)', (rid, minutes))
        for index, capacity in enumerate(TABLE_CAPACITIES, 1):
            db.execute('INSERT INTO dining_tables(restaurant_id,label,capacity) VALUES(?,?,?)',
                       (rid, 'T%02d' % index, capacity))
        closed_monday = name == CLOSED_MONDAY
        for weekday in range(7):
            if closed_monday and weekday == 0:
                continue
            db.execute('INSERT INTO service_periods(restaurant_id,weekday,label,open_min,close_min) VALUES(?,?,?,?,?)',
                       (rid, weekday, 'Lunch', LUNCH[0], LUNCH[1]))
            db.execute('INSERT INTO service_periods(restaurant_id,weekday,label,open_min,close_min) VALUES(?,?,?,?,?)',
                       (rid, weekday, 'Dinner', DINNER[0], DINNER[1]))
        tables_of[rid] = [dict(row) for row in db.execute(
            'SELECT id,capacity FROM dining_tables WHERE restaurant_id=? ORDER BY label', (rid,))]

    # The five documented demo accounts keep their ids (1-5); tests and README
    # refer to them, and the large profile is a superset of the demo one.
    demo_accounts = (
        ('customer@demo.test', 'Alex Chen', 'customer', None),
        ('manager@demo.test', 'Jamie Wong', 'manager', venue_ids[0]),
        ('other@demo.test', 'Taylor Lee', 'customer', None),
        ('manager2@demo.test', 'Robin Chan', 'manager', venue_ids[0]),
        ('manager3@demo.test', 'Sam Patel', 'manager', venue_ids[1]),
    )
    for email, name, role, rid in demo_accounts:
        uid = db.execute('INSERT INTO users(email,name,password,role,restaurant_id) VALUES(?,?,?,?,?)',
                         (email, name, hashed, role, rid)).lastrowid
        if role == 'manager':
            manager_of.setdefault(rid, uid)

    # Every venue needs a manager: the attendance log records who marked a
    # guest, and a venue without one could not have any completed history.
    for index, rid in enumerate(venue_ids):
        if rid in manager_of:
            continue
        manager_of[rid] = db.execute(
            'INSERT INTO users(email,name,password,role,restaurant_id) VALUES(?,?,?,?,?)',
            ('venue%02d@demo.test' % (index + 1), FIRST_NAMES[index % 40] + ' ' + LAST_NAMES[index % 30],
             hashed, 'manager', rid)).lastrowid

    first_customer = db.execute('SELECT COALESCE(MAX(id),0)+1 FROM users').fetchone()[0]
    customer_ids = list(range(first_customer, first_customer + customers))
    for offset, uid in enumerate(customer_ids):
        db.execute('INSERT INTO users(email,name,password,role,restaurant_id) VALUES(?,?,?,?,?)',
                   ('guest%05d@demo.test' % (offset + 1),
                    FIRST_NAMES[offset % 40] + ' ' + LAST_NAMES[(offset // 40) % 30], hashed, 'customer', None))

    # --- reservations -----------------------------------------------------
    now_local = now_utc + dt.timedelta(minutes=OFFSET)
    span = days + 30  # 30 days of future bookings keep the workspace alive
    periods = [(LUNCH[0], LUNCH[1]), (DINNER[0], DINNER[1])]
    slots = len(venue_ids) * span * len(periods) * len(TABLE_CAPACITIES)
    rate = min(.9, bookings / slots)

    insert_cols = ['user_id', 'table_id', 'start_at', 'end_at', 'party_size', 'status', 'note', 'source',
                   'confirmed_at', 'confirmed_by']
    if has_venue:
        insert_cols.append('restaurant_id')
    if has_created:
        insert_cols.append('created_at')
    statement = 'INSERT INTO reservations(%s) VALUES(%s)' % (','.join(insert_cols), ','.join('?' * len(insert_cols)))

    rows = []
    for position, rid in enumerate(venue_ids):
        manager = manager_of[rid]
        closed_monday = VENUES[position][0] == CLOSED_MONDAY
        for back in range(days, -30, -1):
            day = today - dt.timedelta(days=back)
            if closed_monday and day.weekday() == 0:
                continue
            for open_min, close_min in periods:
                for table in tables_of[rid]:
                    if rng.random() >= rate:
                        continue
                    duration = rng.choice((60, 90, 120))
                    latest = close_min - duration
                    if latest < open_min:
                        continue
                    start_min = rng.randrange(open_min, latest + 1, GRID)
                    start_local = dt.datetime.combine(day, dt.time(start_min // 60, start_min % 60))
                    start = to_utc(start_local, OFFSET)
                    end = start + dt.timedelta(minutes=duration)
                    party = rng.randint(1, min(table['capacity'], 8))
                    source = rng.choices(('online', 'phone', 'walk_in'), weights=(.7, .2, .1))[0]
                    note = rng.choice(NOTES) if rng.random() < .12 else None
                    confirmed_at = confirmed_by = None
                    if start_local < now_local:
                        roll = rng.random()
                        status = 'attended' if roll < .88 else ('no_show' if roll < .96 else 'booked')
                    else:
                        status = 'cancelled' if rng.random() < .05 else 'booked'
                        if status == 'booked' and rng.random() < .3:
                            confirmed_at = max(start - dt.timedelta(hours=rng.randint(2, 40)),
                                               now_local - dt.timedelta(hours=1))
                            confirmed_by = manager
                    if status in ('attended', 'no_show') and rng.random() < .04:
                        status = 'booked'  # outcomes a busy shift never recorded
                    values = [customer_ids[rng.randrange(len(customer_ids))], table['id'],
                              start.isoformat(timespec='minutes'), end.isoformat(timespec='minutes'),
                              party, status, note, source,
                              confirmed_at.isoformat(timespec='minutes') if confirmed_at else None,
                              confirmed_by]
                    if has_venue:
                        values.append(rid)
                    if has_created:
                        values.append((start - dt.timedelta(days=rng.randint(1, 45))).isoformat(timespec='minutes'))
                    rows.append(values)
                    if len(rows) >= 5000:
                        db.executemany(statement, rows)
                        rows.clear()
    if rows:
        db.executemany(statement, rows)

    # Completed sittings get their attendance row in one set-based insert. The
    # recorder is the lowest-id manager of the reservation's venue.
    first_reservation = db.execute('SELECT MIN(id) FROM reservations').fetchone()[0]
    db.execute(
        'INSERT INTO attendance_records(reservation_id,outcome,recorded_by,recorded_at) '
        'SELECT r.id,r.status,m.uid,r.end_at FROM reservations r '
        'JOIN dining_tables t ON t.id=r.table_id '
        'JOIN (SELECT restaurant_id,MIN(id) uid FROM users WHERE role=? GROUP BY restaurant_id) m '
        'ON m.restaurant_id=t.restaurant_id '
        'WHERE r.status IN (?,?) AND r.id>=?',
        ('manager', 'attended', 'no_show', first_reservation))

    # A few open waitlist requests so the settings page has something to notify.
    for index, rid in enumerate(venue_ids):
        db.execute('INSERT INTO waitlist_requests(user_id,restaurant_id,date,from_min,to_min,party_size,note,status,created_at) '
                   'VALUES(?,?,?,?,?,?,?,?,?)',
                   (customer_ids[index], rid, (today + dt.timedelta(days=1)).isoformat(), 1140, 1200, 2,
                    'Any table near the window.' if index % 3 == 0 else None, 'active',
                    now_utc.isoformat(timespec='minutes')))

    for uid in customer_ids:
        refresh_risk(db, uid)

    counts = {name: db.execute('SELECT COUNT(*) FROM %s' % name).fetchone()[0]
              for name in ('restaurants', 'users', 'dining_tables', 'service_periods',
                           'venue_durations', 'reservations', 'attendance_records', 'waitlist_requests')}
    return counts
