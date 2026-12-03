PRAGMA foreign_keys=ON;
-- One restaurant may have many managers; every manager belongs to exactly one restaurant.
CREATE TABLE restaurants(
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  cuisine TEXT NOT NULL,
  location TEXT NOT NULL,
  address TEXT,
  phone TEXT,
  price_level TEXT CHECK(price_level IS NULL OR price_level IN ('$','$$','$$$','$$$$')),
  description TEXT,
  -- Fixed offset from UTC for this venue's service periods. A demo stand-in for IANA
  -- zones (stdlib zoneinfo has no database on Windows); no DST support.
  utc_offset_min INTEGER NOT NULL DEFAULT 0 CHECK(utc_offset_min BETWEEN -720 AND 840),
  -- Start times are offered on this grid inside a service period (17:00, 17:30, ...).
  slot_interval_min INTEGER NOT NULL DEFAULT 30 CHECK(slot_interval_min IN (15,30,45,60,90,120))
);
CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','manager')), restaurant_id INTEGER REFERENCES restaurants(id), CHECK((role='manager')=(restaurant_id IS NOT NULL)));
CREATE INDEX idx_restaurant_managers ON users(restaurant_id);
-- The sittings a venue sells. A guest picks one; the table is held for exactly that long.
CREATE TABLE venue_durations(restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), minutes INTEGER NOT NULL CHECK(minutes IN (60,90,120)), PRIMARY KEY(restaurant_id,minutes));
CREATE TABLE dining_tables(id INTEGER PRIMARY KEY, restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), label TEXT NOT NULL, capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 20), active INTEGER NOT NULL DEFAULT 1 CHECK(active IN (0,1)), UNIQUE(restaurant_id,label));
-- weekday: 0=Monday. open_min/close_min are minutes from local midnight; close may be 1440.
CREATE TABLE service_periods(id INTEGER PRIMARY KEY, restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), weekday INTEGER NOT NULL CHECK(weekday BETWEEN 0 AND 6), label TEXT NOT NULL, open_min INTEGER NOT NULL CHECK(open_min BETWEEN 0 AND 1439), close_min INTEGER NOT NULL CHECK(close_min BETWEEN 1 AND 1441), CHECK(close_min>open_min), UNIQUE(restaurant_id,weekday,label));
CREATE INDEX idx_service_periods ON service_periods(restaurant_id,weekday);
CREATE TABLE reservations(
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  table_id INTEGER NOT NULL REFERENCES dining_tables(id),
  -- Denormalised from dining_tables so every venue-scoped query is one index
  -- range instead of a probe per table. Kept honest by reservation_venue_guard.
  restaurant_id INTEGER NOT NULL REFERENCES restaurants(id),
  -- Every timestamp is 'YYYY-MM-DDTHH:MM' and the ordering rules (end_at>start_at,
  -- the overlap trigger, the service-window trigger) compare them as TEXT. A writer
  -- that used a different rendering would silently defeat all of them, so the
  -- format itself is a constraint now.
  start_at TEXT NOT NULL CHECK(start_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'),
  end_at TEXT NOT NULL CHECK(end_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'),
  -- The sitting length, derived once so constraints and reports never recompute
  -- it from two timestamps (and so it can be indexed or grouped on directly).
  duration_min INTEGER GENERATED ALWAYS AS
    (CAST(round((julianday(end_at)-julianday(start_at))*1440) AS INTEGER)) STORED,
  party_size INTEGER NOT NULL CHECK(party_size BETWEEN 1 AND 20),
  status TEXT NOT NULL DEFAULT 'booked' CHECK(status IN ('booked','cancelled','attended','no_show')),
  note TEXT CHECK(note IS NULL OR length(note)<=500),
  source TEXT NOT NULL DEFAULT 'online' CHECK(source IN ('online','phone','walk_in')),
  -- When the guest booked (UTC, same format as the other timestamps). Lead-time
  -- analysis, channel conversion and duplicate-booking investigations all need it,
  -- and it cannot be reconstructed once the row exists.
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M','now'))
    CHECK(created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'),
  -- The manager called the guest and the time is settled. Cleared when the time moves.
  confirmed_at TEXT,
  confirmed_by INTEGER REFERENCES users(id),
  CHECK((confirmed_at IS NULL)=(confirmed_by IS NULL)),
  CHECK(end_at>start_at)
);
CREATE INDEX idx_booking_overlap ON reservations(table_id,status,start_at,end_at);
CREATE INDEX idx_user_history ON reservations(user_id,start_at DESC);
-- Venue-scoped reads: timeline, ledger, dashboard, insights, waitlist checks.
CREATE INDEX idx_res_venue_start ON reservations(restaurant_id,start_at);
-- The dashboard's "booked from now on" counter and the ledger's status filter.
CREATE INDEX idx_res_venue_status_start ON reservations(restaurant_id,status,start_at DESC,id DESC);
-- The per-guest badge inside a venue: covering lookup, no table join.
CREATE INDEX idx_res_user_venue_status ON reservations(user_id,restaurant_id,status);
CREATE TABLE attendance_records(reservation_id INTEGER PRIMARY KEY REFERENCES reservations(id), outcome TEXT NOT NULL CHECK(outcome IN ('attended','no_show')), recorded_by INTEGER NOT NULL REFERENCES users(id), recorded_at TEXT NOT NULL CHECK(recorded_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'));
CREATE TABLE risk_profiles(user_id INTEGER PRIMARY KEY REFERENCES users(id), completed INTEGER NOT NULL, no_shows INTEGER NOT NULL, flagged INTEGER NOT NULL CHECK(flagged IN (0,1)), updated_at TEXT NOT NULL);
-- A request to be told when a matching slot opens. Never holds a table.
CREATE TABLE waitlist_requests(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), date TEXT NOT NULL CHECK(date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'), from_min INTEGER NOT NULL CHECK(from_min BETWEEN 0 AND 1439), to_min INTEGER NOT NULL CHECK(to_min BETWEEN 1 AND 1440), party_size INTEGER NOT NULL CHECK(party_size BETWEEN 1 AND 20), note TEXT CHECK(note IS NULL OR length(note)<=500), status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','notified','fulfilled','expired')), created_at TEXT NOT NULL CHECK(created_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]'), CHECK(to_min>from_min));
CREATE INDEX idx_waitlist_restaurant ON waitlist_requests(restaurant_id,date,status);
CREATE TRIGGER booking_capacity BEFORE INSERT ON reservations WHEN NEW.party_size>(SELECT capacity FROM dining_tables WHERE id=NEW.table_id) BEGIN SELECT RAISE(ABORT,'Table capacity exceeded'); END;
-- status<>'cancelled' instead of an IN list: SQLite 3.38.4 (shipped with
-- Python 3.11 on Windows) can return false overlaps for IN(...) plus a range
-- on the covering index, which blocks otherwise free tables after ANALYZE.
CREATE TRIGGER booking_overlap BEFORE INSERT ON reservations WHEN NEW.status='booked' AND EXISTS(SELECT 1 FROM reservations WHERE table_id=NEW.table_id AND status<>'cancelled' AND start_at<NEW.end_at AND end_at>NEW.start_at) BEGIN SELECT RAISE(ABORT,'Table already booked'); END;
-- Rescheduling and party-size changes must face the same rules as insertion.
CREATE TRIGGER booking_capacity_update BEFORE UPDATE OF party_size,table_id ON reservations WHEN NEW.party_size>(SELECT capacity FROM dining_tables WHERE id=NEW.table_id) BEGIN SELECT RAISE(ABORT,'Table capacity exceeded'); END;
-- The denormalised venue must always equal the venue that owns the table, so no
-- writer (seed, import, ad-hoc SQL) can produce a row the venue queries would miss.
CREATE TRIGGER reservation_venue_guard BEFORE INSERT ON reservations
WHEN NEW.restaurant_id<>(SELECT restaurant_id FROM dining_tables WHERE id=NEW.table_id)
BEGIN SELECT RAISE(ABORT,'Reservation venue does not match its table'); END;
CREATE TRIGGER reservation_venue_guard_update BEFORE UPDATE OF table_id,restaurant_id ON reservations
WHEN NEW.restaurant_id<>(SELECT restaurant_id FROM dining_tables WHERE id=NEW.table_id)
BEGIN SELECT RAISE(ABORT,'Reservation venue does not match its table'); END;
-- A venue may only sell the sittings it advertises. Checked on the write, not by a
-- foreign key, so a venue can still retire a duration its history already uses
-- (the settings page does exactly that); the check then only applies to new writes.
CREATE TRIGGER booking_duration BEFORE INSERT ON reservations
WHEN NEW.duration_min NOT IN (SELECT minutes FROM venue_durations WHERE restaurant_id=NEW.restaurant_id)
BEGIN SELECT RAISE(ABORT,'That sitting length is not offered by the venue'); END;
CREATE TRIGGER booking_duration_update BEFORE UPDATE OF start_at,end_at,restaurant_id ON reservations
WHEN NEW.duration_min NOT IN (SELECT minutes FROM venue_durations WHERE restaurant_id=NEW.restaurant_id)
BEGIN SELECT RAISE(ABORT,'That sitting length is not offered by the venue'); END;
-- The UPDATE counterpart uses the same predicate for the same reason.
CREATE TRIGGER booking_overlap_update BEFORE UPDATE OF start_at,end_at,table_id,status ON reservations WHEN NEW.status='booked' AND EXISTS(SELECT 1 FROM reservations WHERE id<>NEW.id AND table_id=NEW.table_id AND status<>'cancelled' AND start_at<NEW.end_at AND end_at>NEW.start_at) BEGIN SELECT RAISE(ABORT,'Table already booked'); END;
-- A sitting must sit entirely inside one service period of its venue's weekday, and
-- inside a single local day. Enforced here as well as in the API so no writer (seed
-- script, import, ad-hoc SQL) can create a bar that falls outside opening hours.
CREATE TRIGGER booking_service_window BEFORE INSERT ON reservations
WHEN NOT EXISTS (
  SELECT 1 FROM dining_tables t
    JOIN restaurants s ON s.id=t.restaurant_id
    JOIN service_periods p ON p.restaurant_id=s.id
  WHERE t.id=NEW.table_id
    AND p.weekday=(CAST(strftime('%w',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)+6)%7
    AND date(NEW.start_at,(s.utc_offset_min||' minutes'))=date(NEW.end_at,(s.utc_offset_min||' minutes'))
    AND p.open_min<=CAST(strftime('%H',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)*60+CAST(strftime('%M',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)
    AND p.close_min>=CAST(strftime('%H',NEW.end_at,(s.utc_offset_min||' minutes')) AS INTEGER)*60+CAST(strftime('%M',NEW.end_at,(s.utc_offset_min||' minutes')) AS INTEGER)
)
BEGIN SELECT RAISE(ABORT,'Outside service hours'); END;
CREATE TRIGGER booking_service_window_update BEFORE UPDATE OF start_at,end_at,table_id ON reservations
WHEN NOT EXISTS (
  SELECT 1 FROM dining_tables t
    JOIN restaurants s ON s.id=t.restaurant_id
    JOIN service_periods p ON p.restaurant_id=s.id
  WHERE t.id=NEW.table_id
    AND p.weekday=(CAST(strftime('%w',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)+6)%7
    AND date(NEW.start_at,(s.utc_offset_min||' minutes'))=date(NEW.end_at,(s.utc_offset_min||' minutes'))
    AND p.open_min<=CAST(strftime('%H',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)*60+CAST(strftime('%M',NEW.start_at,(s.utc_offset_min||' minutes')) AS INTEGER)
    AND p.close_min>=CAST(strftime('%H',NEW.end_at,(s.utc_offset_min||' minutes')) AS INTEGER)*60+CAST(strftime('%M',NEW.end_at,(s.utc_offset_min||' minutes')) AS INTEGER)
)
BEGIN SELECT RAISE(ABORT,'Outside service hours'); END;
PRAGMA user_version=10;
