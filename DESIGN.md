# Design notes

## Architecture

Browser → JSON/HTTP → Python WSGI service → SQLite (WAL + foreign keys).

The front end has no build step: `index.html` is just the shell, `core.js` provides requests, routing, feedback and overlays, `manager.js` / `customer.js` each render one side, `base.css` holds the shared tokens and components, and each side has its own supplementary stylesheet. Views are rendered by script, so the two sides can be developed in parallel without editing the same file.

```mermaid
erDiagram
  RESTAURANTS ||--o{ USERS : "has managers"
  RESTAURANTS ||--o{ DINING_TABLES : contains
  RESTAURANTS ||--o{ SERVICE_PERIODS : opens
  RESTAURANTS ||--o{ VENUE_DURATIONS : sells
  RESTAURANTS ||--o{ WAITLIST_REQUESTS : receives
  RESTAURANTS ||--o{ RESERVATIONS : "hosts (denormalised)"
  USERS ||--o{ RESERVATIONS : makes
  USERS ||--o{ WAITLIST_REQUESTS : asks
  DINING_TABLES ||--o{ RESERVATIONS : allocated
  RESERVATIONS ||--o| ATTENDANCE_RECORDS : records
  USERS ||--o| RISK_PROFILES : summarizes
```

The entity tables are centred on users, restaurants, dining tables, service periods and reservations; fields depend on the primary key and are organised in 3NF. Restaurant-to-manager is 1:N, expressed by the `users.restaurant_id` foreign key; `CHECK((role='manager')=(restaurant_id IS NOT NULL))` hands role/venue consistency to the database. `service_periods` stores local minutes per weekday + meal period (in the demo data a venue has at most 14 rows per week); the server only forbids same-day overlaps and duplicate labels, and does not limit a day to two periods; `venue_durations` is a multi-valued table holding only "which sitting lengths this venue sells" (60/90/120), and `restaurants.slot_interval_min` holds the start-time grid (15–120 minutes). `dining_tables.active` is a soft delete that keeps the foreign keys of historical reservations. `waitlist_requests` is only a "notify me if a table frees up" request that **holds no table**, so it has no foreign-key relationship with `reservations`. `attendance_records` is deliberate, controlled redundancy alongside reservation state; `risk_profiles` is a deliberate denormalised cache; `reservations.confirmed_at/confirmed_by` is orthogonal to `status` — "confirmed by the restaurant" is not a lifecycle state, and must still be judgeable separately after a cancellation or reschedule.

`reservations` has two deliberate denormalisations, both kept consistent by the database:

- `restaurant_id` is copied from the owning table. Venue-scoped queries (timeline, ledger, dashboard, insights) are therefore a single index range scan instead of "enumerate the venue's tables, then look each one up". Two guard triggers (insert; change table/venue) keep it equal to `dining_tables.restaurant_id`, which seed scripts or hand-written SQL cannot bypass.
- `duration_min` is a STORED generated column derived from the `julianday` difference, and the `booking_duration` trigger requires it to be one of the venue's sold lengths. A composite foreign key is avoided so that "retiring a length" stays possible (Settings deletes lengths that history still uses); validation happens only when a reservation is written.

`created_at` records when the booking was made (UTC, same format as the other timestamps): lead time, channel conversion and duplicate-submission checks all need it, and it cannot be reconstructed later.

## Time model

`start_at` / `end_at` in the database are UTC ISO text without a timezone suffix, precise to the minute. Service periods are expressed in the **venue's local clock** (weekday + minutes from midnight), so every restaurant carries a `utc_offset_min` (480 in the demo, i.e. UTC+8), and the server uses it to convert UTC to the venue clock before checking service hours.

IANA timezone names are not used because Python's standard-library `zoneinfo` has no timezone database on Windows, and pulling in `tzdata` would break "no third-party dependencies". The cost is no DST support — this project targets fixed-offset local demos, and the trade-off is documented in the comments in `schema.sql`. Service periods that cross midnight (22:00–02:00, say) are unsupported: `close_min` must be greater than `open_min`, and a reservation must fall within one local date.

## Concurrency and consistency

A reservation write first runs `BEGIN IMMEDIATE` to take SQLite's write transaction, then checks capacity and overlap in the application, with database triggers as the backstop. SQLite serialises writers, and other writers wait up to 15 seconds. Intervals are `[start_at,end_at)`, so the next booking can start the moment the previous one ends. Cancelling frees the table; completed history keeps its occupancy.

There are ten triggers, one insert-plus-update pair for each of five constraint classes: **capacity**, **overlap**, **service hours**, **sitting length**, **venue ownership**. The pairs are what make rescheduling possible — if only INSERT were intercepted, `UPDATE start_at` would bypass every constraint. The service-hours trigger does not depend on application parameters: it uses `strftime` and `restaurants.utc_offset_min` to convert `NEW.start_at` / `NEW.end_at` into local weekday and minutes, and requires the whole interval to fall inside one `service_periods` row on the same local day; the sitting-length trigger compares the `duration_min` generated column against `venue_durations`; the venue-ownership trigger keeps `reservations.restaurant_id` consistent with the table. These rules live in the database, so seed scripts, import scripts or hand-written SQL cannot get around them. A reschedule completes in one `BEGIN IMMEDIATE` transaction; on failure it rolls back and leaves nothing half-changed. A reschedule also clears `confirmed_at`: the customer confirmed that time, not that table.

Attendance updates, the attendance record and the risk-cache refresh run in one transaction. A booking may be cancelled before it starts; attendance can only be recorded after the start; a no-show only after the end. Managers can only touch reservations and tables of their own restaurant; several managers at one venue share the same permissions. Customers can only access their own reservations: they can edit the note while the booking is not in a terminal state, and cancel or reschedule before it starts.

## Manager workspace

Managers land directly on **Today**, which answers "what does this shift need now?" in one screen:

- **KPI bar**: the `today` section computes four cards in one pass — **today's bookings** and **today's guests** (everything not cancelled that day, including recorded outcomes), **seats occupied now** (`start_at <= now < end_at` summed party_size / sellable seats), and **pending count**. The first two cards carry a "how many are left" subtitle (`remaining_bookings/remaining_guests`) so the numbers do not fall to zero at the end of the day and do not fight the timeline and `Handled today` on the same screen. The top-level `bookings/guests/customers` (and `flagged_customers/flagged_ratio`) of `/api/dashboard` are a `booked` summary from now on and do not feed these four cards; the risk badges in ledger rows are computed on the fly by the per-venue `store_stats()`.
- **To-do list** (`/api/actions`): the server sorts five signal types by urgency and returns each with "fact + advice + one action": late and not arrived (`start_at` passed 15 minutes ago, `end_at` not yet reached, still `booked`), ended without an outcome (`end_at` passed, still `booked`), starting within the hour, guest needs confirmation, large table or has a note. The thresholds are constants (`LATE_GRACE_MIN`, `IMMINENT_MIN`) so they are easy to test. Times in the facts are rendered on the venue clock (UTC is stored; the server converts with `utc_offset_min`).
- **Confirmed and folded**: the "needs confirmation" item gets `Mark confirmed` directly, and the drawer can confirm/undo as well; confirmed, cancelled and recorded bookings for the day leave the to-do list and fold into `Handled today · N`. Confirmation is only possible before the start and only by a manager of that venue.
- **Table timeline** (`/api/timeline?date=`): one row per table, service hours on the horizontal axis, booking blocks positioned on the venue clock; blocks whose handover is under 15 minutes get hatching (`tight`), and blocks outside service hours are faded with a dashed border. The latter now only signals a data anomaly — neither the write path nor the triggers allow an out-of-hours block, and conflict detection stays as defence.
- **Ledger** (`/api/reservations`): grouped by day; rows carry the guest badge (needs confirmation / regular / first visit / no-show ratio) and the confirmation state; filters are pushed down into SQL and `total` is returned separately from `LIMIT`, so nothing is silently truncated.
- **Settings**: service hours (add/edit/delete per weekday, `POST/PATCH/DELETE /api/service-periods`), booking rules (grid and sellable lengths, `PATCH /api/settings`), table capacity, deactivate/activate (deactivation is refused while future bookings remain), waitlist and "notify". When a day is shortened or closed and existing future bookings would fall outside the new hours, the whole change is rejected and the number of affected bookings is reported.
- **Insight**: the range is configurable (7/14/30/90 days or a custom start/end date, `GET /api/insights?days=|from=&to=`); the line chart has both axes, a grid and a per-day table, sources are a pie chart, the party-size table gives "completed + no-show rate", and the rule is explained. Series are zero-filled: a day with no bookings is still a point on the line.

State actions are decided by the time window; the front end no longer assembles buttons itself: not started → cancel; started but not ended → attended; ended → attended / no-show. After submitting, that row locks to its outcome. This fixes the old bug where Attended and No-show appeared together after the end.

## Guest history and no-show signal

Rule: a guest is flagged "needs confirmation" when, among their last 20 completed bookings (attended/no_show) **at that restaurant**, at least 3 are completed and the no-show ratio is at least 30%. Cancellations and unfinished `booked` rows are excluded from the denominator.

**Computing per restaurant rather than across venues** is deliberate: a manager must be able to explain a badge with evidence they can see; cross-venue aggregation would turn a regular at one venue into an indefensible label and would leak other venues' business data to this one. `store_stats()` uses a window function (`ROW_NUMBER() OVER (PARTITION BY user_id ...)`) to take each guest's latest 20 rows in one query for the whole page.

`risk_profiles` is still a site-wide cache (`refresh_risk()` refreshes it on terminal transitions), but the customer records page (`/api/me/records`) only reads its `updated_at`; the badge itself is computed on the fly from the same per-venue window, and the manager side does not read it. The wording avoids "flag / risky" and consistently says "Needs confirmation", with the sample size shown in the detail drawer.

This is an explainable course rule, not a trained prediction model; it uses no demographic features, never auto-declines a booking, and is not shared across venues.

## Customer journey

Search → restaurant details (hours, address, phone, price level, **sitting lengths**, available slots) → pick a slot → **confirmation step** (time, **length**, table, party, note, policy) → submit. Result cards no longer book directly — the old version wrote to the database on a single tap on a table, so a mis-tap booked. Sitting lengths come from `venue_durations`; changing the length recomputes "the last time a sitting can still start": a 120-minute table closes earlier than a 60-minute one. The slot strip is grouped by meal period and shows the day's whole grid (times already past are no longer listed; only `open` / `full` remain): sold-out slots are greyed out and can be opened for nearby times and the waitlist, so the guest no longer sees only the first six bookable times.

When nothing is free, nearby slots are offered alongside "notify me when a table frees up": this writes `waitlist_requests`, **locks no table**, and the response copy says explicitly "This does not hold a table". Managers can mark a request as notified on the Settings page.

"My bookings" is split into Upcoming / Past, supports cancelling (with a second confirmation), adding a note and downloading `.ics`; bookings confirmed by the restaurant show `Confirmed by restaurant`. The bottom of the page shows the guest's own visit history and the rule behind it — the person being assessed should be able to see the same data.

## Rendering model

There is no framework, so "don't reload the whole page" has to be implemented by hand. `core.js` splits rendering into two modes:

- **Hard render** (`render()`): used when switching pages. Clear `#view`, paint a skeleton, then build the new page. Navigation changes the content anyway, so a skeleton is honest here.
- **Soft render** (`refresh()`): used when data on the same page changes. The new page is built off-screen (a detached `div`) and swapped in **all at once** on success; meanwhile the page the reader sees does not move a pixel. On failure the old page is kept and only a notice is shown, rather than replacing a working screen with an error page. Scroll position is recorded before the swap and restored after it — the old full rebuild used to throw long pages (Settings, Insight) back to the top. An increasing `renderSeq` discards stale responses: on a double click the earlier request must not overwrite the later one.

Frequently used controls skip page rendering entirely and change only their own region:

- Ledger filters: the `scope/status/table` `<select>` nodes are not rebuilt; only the results area and the "N booking(s) match" line change.
- Timeline date arrows: only the timeline is requested and replaced; KPIs, to-dos and headers stay put.
- Customer party / date / sitting: only the slot strip is redrawn, keeping the control nodes and focus; clicking a slot only flips `aria-pressed` instead of rebuilding the whole strip.
- Insight range: only the report area changes, and the date inputs are echoed back.

`.is-busy` dimming only appears after 140 ms; local requests usually return within 10 ms, so in the normal case the screen does not flicker at all. Skeletons are reserved for the first load, when there is genuinely nothing to show. Notices (`#status`) are a fixed overlay at the bottom and no longer occupy document flow — otherwise every action would push the page down 58 px and bounce it back.

## Accessibility and constraints

The page announces state with `role="status"`; field errors use `role="alert"` and appear next to the field; tables have `caption` and `th[scope]`, and narrow screens stack rows into cards with `stack-mobile`; `*:focus-visible` has a visible outline; primary buttons and regular inputs are 40 px tall, while `.btn-small` and the small buttons in the timeline and service hours are 28–38 px. Zero third-party dependencies: no framework, icon library, chart library or CDN requests — the timeline and line chart are hand-written DOM/SVG.

## Indexes and sample queries

```sql
-- One customer's history; idx_user_history supports user filtering and time order.
SELECT * FROM reservations WHERE user_id = 1 ORDER BY start_at DESC LIMIT 20;

-- A manager's ledger: every booking of the restaurant the manager belongs to.
-- No table join is needed for the filter: idx_res_venue_start supplies the filter and the order.
SELECT * FROM reservations WHERE restaurant_id = ? ORDER BY start_at DESC LIMIT 200;

-- Today's timeline for one venue (idx_res_venue_start on restaurant_id,start_at).
SELECT * FROM reservations
WHERE restaurant_id = ? AND status <> 'cancelled'
  AND start_at < ? AND end_at > ? ORDER BY start_at;

-- Per-guest outcome counts for one venue, most recent 20 each (SQLite window function).
SELECT user_id, COUNT(*) completed, SUM(no_show) no_shows FROM (
  SELECT h.user_id, (h.status='no_show') no_show,
         ROW_NUMBER() OVER (PARTITION BY h.user_id ORDER BY h.start_at DESC, h.id DESC) rn
  FROM reservations h
  WHERE h.restaurant_id = ? AND h.status IN ('attended','no_show')
) WHERE rn <= 20 GROUP BY user_id;

-- A table's overlapping active allocations; parameters are UTC.
SELECT id FROM reservations
WHERE table_id = ? AND status IN ('booked','attended','no_show')
  AND start_at < ? AND end_at > ?;

-- Is a requested slot inside a service period? (venue clock, weekday 0=Monday)
SELECT * FROM service_periods
WHERE restaurant_id = ? AND weekday = ? AND open_min <= ? AND close_min >= ?;

-- The containment rule the trigger enforces, as a query: rows that would be stranded.
SELECT r.id FROM reservations r
JOIN dining_tables t ON t.id = r.table_id JOIN restaurants s ON s.id = t.restaurant_id
WHERE NOT EXISTS (
  SELECT 1 FROM service_periods p WHERE p.restaurant_id = s.id
    AND p.weekday = (CAST(strftime('%w', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER) + 6) % 7
    AND date(r.start_at, (s.utc_offset_min || ' minutes')) = date(r.end_at, (s.utc_offset_min || ' minutes'))
    AND p.open_min <= CAST(strftime('%H', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER) * 60
                   + CAST(strftime('%M', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER)
    AND p.close_min >= CAST(strftime('%H', r.end_at, (s.utc_offset_min || ' minutes')) AS INTEGER) * 60
                    + CAST(strftime('%M', r.end_at, (s.utc_offset_min || ' minutes')) AS INTEGER)
);

-- "Needs you now" from the other side: booked, never confirmed, already ended.
SELECT id, start_at FROM reservations
WHERE restaurant_id = ? AND status = 'booked' AND confirmed_at IS NULL AND end_at <= ?;
```

Indexes and plans were measured on 60,000 rows, not guessed from the DDL: of the venue/customer-dimension indexes added during optimisation, only `idx_res_venue_start`, `idx_res_venue_status_start` and `idx_res_user_venue_status` were kept; the tried "per-table + start_at" candidate actually made the availability query twice as slow (a covering index fell back to the table) and was rejected. The ledger's final plan depends on `ANALYZE` statistics, so every `--init` ends with `ANALYZE`. Full before/after numbers, rejected candidates and reproduction commands are in [`docs/db-optimization-report.md`](docs/db-optimization-report.md).

## Performance notes

The large profile (`python app.py --init --profile large`) is for load testing and demos: 12 restaurants, 144 tables, 515 accounts, about 60,000 reservations. `bench_db.py` samples the real request path through `dispatch()` and writes JSON for run-to-run comparison. On that data, before and after optimisation: ledger first page 396 → 38 ms, deep pagination 1780 → 34 ms, timeline 17.0 → 13.7 ms, write path unchanged (12.0 ms).

## Security and scope

PBKDF2-SHA256 (200,000 iterations, random salt), random session tokens, 8-hour expiry, HttpOnly/SameSite cookies, a custom header on write endpoints (with CORS disabled), parameterised SQL, and role- and ownership-based authorisation.

`PATCH` goes through the same checks: `/api/tables/{id}`, `/api/reservations/{id}`, `/api/service-periods/{id}` and `/api/settings` all require the restaurant/user in the session to match the resource owner; customers may only edit their own notes, managers may only edit their own venue's tables, service hours and rules, and only that venue's managers can mark "confirmed". Deleting a service period uses `DELETE /api/service-periods/{id}`, which likewise requires the custom header and a session.

This is a local teaching implementation: in-memory sessions only suit a single process; there is no public registration, password reset, login rate limiting, payment, SMS/email notifications, reviews, or restaurant holiday calendar (only regular weekly service hours). The standard-library WSGI server listens on localhost only. A real deployment should use a production server, TLS, persistent sessions and rate limiting.

SQLite suits a reproducible classroom demo, and write throughput is limited by the single-writer model. Extending to PostgreSQL should consider exclusion range constraints, `tstzrange` and transaction retries.
