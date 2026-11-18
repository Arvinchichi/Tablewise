"""Measure the real request paths on a large seeded database.

Every scenario goes through `app.dispatch()` -- the same entry point the WSGI
layer uses -- so the numbers include argument parsing, permission checks and
connection set-up, not just a hand-written SQL statement. One run writes a JSON
file; comparing two JSON files is the before/after evidence for each commit.

    python bench_db.py --label 00-baseline --db bench-00.db --rebuild --out docs/bench/00-baseline.json
    python bench_db.py --label 01-venue    --db bench-01.db --rebuild --out docs/bench/01-venue.json
"""
import argparse
import datetime as dt
import json
import shutil
import sqlite3
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))
import app  # noqa: E402

MANAGER = {'id': 2, 'role': 'manager', 'restaurant_id': 1}
CUSTOMER = {'id': 1, 'role': 'customer', 'restaurant_id': None}
OFFSET = 480


def frozen_now(hour=12, minute=40):
    """Pin the clock the way the test suite does, so runs are comparable."""
    local = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None, microsecond=0) + dt.timedelta(minutes=OFFSET)
    return local.replace(hour=hour, minute=minute, second=0) - dt.timedelta(minutes=OFFSET)


def call(path, data=None, user=MANAGER, method='GET', trace=None):
    db = app.connect()
    if trace is not None:
        db.set_trace_callback(trace.append)
    try:
        return app.dispatch('/api/' + path, method, data or {}, user, db)
    finally:
        db.close()


def scalar(sql, args=()):
    db = app.connect()
    try:
        return db.execute(sql, args).fetchone()[0]
    finally:
        db.close()


def explain(statements):
    """The plan of the last SELECT the scenario actually ran."""
    selects = [text for text in statements if text.lstrip().upper().startswith('SELECT')]
    if not selects:
        return []
    sql = selects[-1]
    db = app.connect()
    try:
        return [row[3] for row in db.execute('EXPLAIN QUERY PLAN ' + sql, (None,) * sql.count('?'))]
    except Exception as exc:  # pragma: no cover - diagnostic only
        return ['explain failed: %s' % exc]
    finally:
        db.close()


def measure(run, iterations=20, warmup=2, rounds=2):
    for _ in range(warmup):
        run()
    per_round = []
    for _ in range(rounds):
        samples = []
        for _ in range(iterations):
            started = time.perf_counter_ns()
            run()
            samples.append((time.perf_counter_ns() - started) / 1e6)
        per_round.append(samples)
    flat = [sample for group in per_round for sample in group]
    medians = [statistics.median(group) for group in per_round]
    spread = (max(medians) - min(medians)) / statistics.median(medians) if statistics.median(medians) else 0
    return {'iterations': len(flat),
            'median_ms': round(statistics.median(flat), 3),
            'p95_ms': round(sorted(flat)[max(0, int(len(flat) * .95) - 1)], 3),
            'round_medians_ms': [round(value, 3) for value in medians],
            'spread': round(spread, 3)}


def read_scenarios(today):
    detail = scalar("SELECT r.id FROM reservations r JOIN dining_tables t ON t.id=r.table_id "
                    "WHERE t.restaurant_id=1 AND r.status='attended' ORDER BY r.id DESC LIMIT 1")
    day = today.isoformat()

    def ledger(offset):
        return lambda trace=None: call('reservations', {'limit': 200, 'offset': offset}, trace=trace)

    return [
        {'name': 'ledger_page1', 'run': ledger(0)},
        {'name': 'ledger_deep_page', 'run': ledger(8000)},
        {'name': 'timeline_today', 'run': lambda trace=None: call('timeline', {'date': day}, trace=trace)},
        {'name': 'dashboard_today', 'run': lambda trace=None: call('dashboard', trace=trace)},
        {'name': 'insights_90d', 'run': lambda trace=None: call('insights', {'days': 90}, trace=trace)},
        {'name': 'insights_365d', 'run': lambda trace=None: call('insights', {'days': 365}, trace=trace)},
        {'name': 'reservation_detail', 'run': lambda trace=None: call('reservations/%d' % detail, trace=trace)},
        {'name': 'my_records', 'run': lambda trace=None: call('me/records', user=CUSTOMER, trace=trace)},
        {'name': 'venue_slots', 'run': lambda trace=None: call('restaurants/1', {'duration': 90, 'party_size': 2, 'slot_limit': 6}, trace=trace)},
        {'name': 'availability_summary', 'run': lambda trace=None: call('availability/summary', {'party_size': 2, 'duration': 90}, trace=trace)},
    ]


def write_scenarios(today, budget):
    """Mutations run on a throwaway copy: a real booking, a real outcome."""
    db = app.connect()
    try:
        pool = [row[0] for row in db.execute(
            "SELECT r.id FROM reservations r JOIN dining_tables t ON t.id=r.table_id "
            "WHERE t.restaurant_id=1 AND r.status='booked' AND r.end_at<? ORDER BY r.id LIMIT ?",
            (app.now().isoformat(timespec='minutes'), budget))]
    finally:
        db.close()

    counter = {'booking': 0, 'outcome': 0}

    def create_booking(trace=None):
        index = counter['booking']
        counter['booking'] += 1
        # Four distinct lunch slots per day, a new day every four calls, so the
        # benchmark never runs out of free tables inside one service period.
        day = today + dt.timedelta(days=3 + index // 4)
        start_min = 720 + (index % 4) * 30  # 12:00, 12:30, 13:00, 13:30
        start = app.to_utc(dt.datetime.combine(day, dt.time(start_min // 60, start_min % 60)), OFFSET)
        end = start + dt.timedelta(minutes=60)
        db = app.connect()
        try:
            free = app.free_tables(db, 1, start.isoformat(timespec='minutes'),
                                   end.isoformat(timespec='minutes'), 2)
        finally:
            db.close()
        assert free, 'no free table for %s' % start.isoformat(timespec='minutes')
        return call('reservations', {'table_id': free[0]['id'], 'start_at': start.isoformat(timespec='minutes'),
                                     'duration': 60, 'party_size': 2, 'note': 'benchmark booking'},
                    user=CUSTOMER, method='POST', trace=trace)

    def record_outcome(trace=None):
        index = counter['outcome']
        counter['outcome'] = index + 1
        assert index < len(pool), 'outcome pool exhausted'
        return call('status', {'id': pool[index], 'status': 'attended'}, method='POST', trace=trace)

    return [{'name': 'create_booking', 'run': create_booking},
            {'name': 'record_outcome', 'run': record_outcome}], len(pool)


def counts():
    names = ('restaurants', 'users', 'dining_tables', 'service_periods', 'reservations',
             'attendance_records', 'waitlist_requests')
    db = app.connect()
    try:
        return {name: db.execute('SELECT COUNT(*) FROM %s' % name).fetchone()[0] for name in names}
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', default='run')
    parser.add_argument('--db', default='bench.db')
    parser.add_argument('--out', default=None)
    parser.add_argument('--rebuild', action='store_true')
    parser.add_argument('--iterations', type=int, default=20)
    parser.add_argument('--rounds', type=int, default=2)
    parser.add_argument('--venues', type=int, default=12)
    parser.add_argument('--customers', type=int, default=500)
    parser.add_argument('--days', type=int, default=730)
    parser.add_argument('--bookings', type=int, default=60000)
    args = parser.parse_args()

    app.now = frozen_now
    today = (app.now() + dt.timedelta(minutes=OFFSET)).date()  # local date of the pinned clock

    db_path = str(Path(args.db).resolve())
    if args.rebuild or not Path(db_path).exists():
        app.DB = db_path
        for suffix in ('', '-wal', '-shm'):
            Path(db_path + suffix).unlink(missing_ok=True)
        started = time.perf_counter()
        app.init_large(args.venues, args.customers, args.days, args.bookings)
        seed_seconds = round(time.perf_counter() - started, 1)
    else:
        seed_seconds = None
    app.DB = db_path

    results = {'meta': {'label': args.label, 'db': Path(db_path).name,
                        'python': sys.version.split()[0], 'sqlite': sqlite3.sqlite_version,
                        'schema_version': app.SCHEMA_VERSION,
                        'profile': {'venues': args.venues, 'customers': args.customers,
                                    'days': args.days, 'bookings': args.bookings},
                        'seed_seconds': seed_seconds, 'rows': counts()},
               'scenarios': {}}

    for scenario in read_scenarios(today):
        stats = measure(scenario['run'], args.iterations, rounds=args.rounds)
        trace = []
        scenario['run'](trace=trace)
        stats['plan'] = explain(trace)
        results['scenarios'][scenario['name']] = stats
        print(f"{scenario['name']:22s} median {stats['median_ms']:9.3f} ms   p95 {stats['p95_ms']:9.3f} ms")

    scratch = db_path + '.write'
    shutil.copyfile(db_path, scratch)
    app.DB = scratch
    try:
        scenarios, pool = write_scenarios(today, max(40, args.iterations * args.rounds + 4))
        for scenario in scenarios:
            stats = measure(scenario['run'], args.iterations, rounds=args.rounds)
            trace = []
            scenario['run'](trace=trace)
            stats['plan'] = explain(trace)
            results['scenarios'][scenario['name']] = stats
            print(f"{scenario['name']:22s} median {stats['median_ms']:9.3f} ms   p95 {stats['p95_ms']:9.3f} ms")
        results['meta']['outcome_pool'] = pool
    finally:
        app.DB = db_path
        Path(scratch).unlink(missing_ok=True)
        for suffix in ('-wal', '-shm'):
            Path(scratch + suffix).unlink(missing_ok=True)

    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding='utf-8')
        print('wrote', out)


if __name__ == '__main__':
    main()
