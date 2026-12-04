# TableWise — Smart Restaurant Reservation and No-Show Risk Management

Track 1 database application development course project. Python 3.10+, standard-library backend + SQLite + vanilla HTML/CSS/JavaScript.

## Quick start

```sh
python app.py --init                  # build the database: 3 restaurants, ~4,400 reservations (the past year + 3 future days), today's shifts
python app.py --init --profile story  # 9 scripted rows + two sold-out sessions (19 rows); the API tests use this profile
python app.py --init --profile large  # 12 restaurants / 144 tables / 515 accounts (13 managers) / ~60,000 reservations
python app.py                         # open http://127.0.0.1:8000
```

On Windows use `py`. An existing database is never overwritten; a schema-version mismatch fails loudly — delete `restaurant.db` (and any `-wal`/`-shm` files) and run `--init` again.

The default profile also adds: a full year of history (Sora closed on Mondays), three sources, four party-size bands, 6 waitlist requests, one 10-minute handover, two sold-out sessions (Ember 20:00 six tables, Sora both bar seats all day), and roughly 15% no-shows over the last 30 days (Alex gets the badge); the seed is deterministic, with row counts varying by a few depending on the run date.

## Accounts

The password is `Demo12345!` for every account. Jade is co-managed by two managers; Sora has no manager yet.

| Email              | Role                                 | Restaurant     |
| ------------------ | ------------------------------------ | -------------- |
| customer@demo.test | Customer (history includes a no-show) | —              |
| manager@demo.test  | Manager                              | Jade & Juniper |
| manager2@demo.test | Manager                              | Jade & Juniper |
| manager3@demo.test | Manager                              | Ember Kitchen  |
| newbie@demo.test   | Customer (no visit history)          | —              |
| other@demo.test    | Customer (clean record)              | —              |

## Restaurants

| Restaurant     | Grid    | Sittings      | Tables                 | Hours                                              |
| -------------- | ------- | ------------- | ---------------------- | -------------------------------------------------- |
| Jade & Juniper | 30 min  | 60 / 90 / 120 | 6 (2/2/4/4/6/8 seats)  | Lunch 11:30–14:30, dinner 17:30–22:00, every day   |
| Ember Kitchen  | 15 min  | 60 / 90       | 6 (2/2/4/4/6/8 seats)  | Lunch 12:00–14:30, dinner 17:00–23:00, every day    |
| Sora Dining    | 30 min  | 120           | 2 (8-seat bar counter) | Dinner only 18:00–22:30, closed Mondays            |

## Customers

- Search → details (address, phone, price level, hours, sitting lengths, available slots) → pick a length and a slot → pick a table → confirm (time/length/table/party/notes/policy) → book.
- The slot strip is grouped into lunch and dinner and lists the whole grid for the day at that sitting length: sold-out slots are greyed out, and opening one offers nearby times and the waitlist (which holds no table); the latest seating time is marked at the bottom and moves earlier when the sitting length changes. Changing party size, date or length only redraws the strip.
- My bookings is split into Upcoming / Past: cancel, add a note, download `.ics`; bookings confirmed by the restaurant show `Confirmed by restaurant`; the bottom of the page shows your own visit history and the rule behind it (a 20-booking window, at least 3 samples).

## Managers

- Signing in lands on Today: four KPIs (today's bookings, expected guests, seat occupancy, pending) and a to-do list (late and not arrived / ended without an outcome / starting within the hour / needs confirmation / large tables and notes), each with an action.
- Items that need confirmation can be `Mark confirmed` directly; confirmed, cancelled and recorded bookings fold into `Handled today`.
- The table timeline gives each table a row, with service hours on the horizontal axis; handovers under 15 minutes are hatched.
- The ledger groups by day; each row carries the guest badge and confirmation state; filters run in SQL and the total is shown explicitly.
- Settings edits service hours (add/edit/delete per weekday), booking rules (start-time grid, sellable sitting lengths), table capacity and activation, plus the waitlist (mark as notified).
- Insight lets you choose the range (presets or custom), draws a line chart with axes and a legend, shows sources as a pie chart, and gives the no-show rate by party-size band in a table; a pre-shift brief can be printed from the top right.

## More

- Data model, time model, constraints and sample queries live in [DESIGN.md](DESIGN.md); the before/after database comparison is in [docs/db-optimization-report.md](docs/db-optimization-report.md).
- Tests: `python -m unittest discover -s tests -v` (80 tests; the view-rendering check is skipped without Node).

## Project structure

```text
5003-tablewise-initial/
├── app.py                      # the only backend: --init seeding, domain queries, /api/* dispatch, threaded WSGI server
├── schema.sql                  # tables / indexes / overlap triggers (SCHEMA_VERSION = 10)
├── seed_bulk.py                # deterministic generator for the large profile (12 venues / 60k bookings by default)
├── static/                     # vanilla front end, no build step, served directly by app.py
│   ├── index.html              # single-page shell; loads core → manager → customer → app
│   ├── core.js                 # TW runtime: request wrapper, DOM helpers, time and formatting, routing, overlays
│   ├── manager.js              # manager views: Today / Bookings / Insight / Settings
│   ├── customer.js             # guest views: search / venue / slot strip / confirmation / My bookings
│   ├── app.js                  # boot script: probe /api/me, then hand over to the router
│   ├── base.css                # design tokens, layout, shared components
│   ├── manager.css             # manager-side styles
│   └── customer.css            # guest-side styles
├── tests/                      # python -m unittest discover -s tests
│   ├── support.py              # shared fixtures: temp database, frozen clock, login and dispatch calls
│   ├── test_booking.py         # booking lifecycle: create, conflict, cancel, reschedule
│   ├── test_customer.py        # search, details, availability and the guest's own records
│   ├── test_manager.py         # shift summary, to-dos, ledger, timeline, tables, insights
│   ├── test_permissions.py     # role and venue isolation
│   ├── test_seed.py            # shape of the demo / story seeds
│   ├── test_settings.py        # service hours, sellable lengths, booking grid
│   ├── test_http.py            # session cookie, request header, static assets
│   ├── test_ui.py              # renders every view in a fake Node DOM (skipped without Node)
│   └── js/
│       ├── dom.cjs             # just enough of a DOM
│       └── view-smoke.cjs      # renders every view against the real server
├── docs/
│   ├── ux-research.md          # UX research report
│   ├── ux-revision-plan.md     # UI revision plan (D1–D22)
│   ├── db-optimization-report.md  # before/after database comparison
│   └── bench/                  # JSON left by each bench_db.py run (00-baseline … 07-final)
├── benchmark.py                # scale benchmark for the no-show query, writes CSV
├── bench_db.py                 # measures real request paths through app.dispatch, writes docs/bench/*.json
├── sample-benchmark.csv        # sample output of benchmark.py
├── DESIGN.md                   # data model, time model, constraints and sample queries
└── README.md
```

`restaurant.db` (created by `--init`), `bench-final.db` (created by `bench_db.py`) and `.shots/` (local screenshots) are runtime artefacts and are ignored by `.gitignore`.
