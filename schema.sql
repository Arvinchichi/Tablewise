PRAGMA foreign_keys=ON;
-- One restaurant may have many managers; every manager belongs to exactly one restaurant.
CREATE TABLE restaurants(id INTEGER PRIMARY KEY, name TEXT NOT NULL, cuisine TEXT NOT NULL, location TEXT NOT NULL);
CREATE TABLE users(id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','manager')), restaurant_id INTEGER REFERENCES restaurants(id), CHECK((role='manager')=(restaurant_id IS NOT NULL)));
CREATE INDEX idx_restaurant_managers ON users(restaurant_id);
CREATE TABLE dining_tables(id INTEGER PRIMARY KEY, restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), label TEXT NOT NULL, capacity INTEGER NOT NULL CHECK(capacity BETWEEN 1 AND 20), UNIQUE(restaurant_id,label));
CREATE TABLE reservations(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), table_id INTEGER NOT NULL REFERENCES dining_tables(id), start_at TEXT NOT NULL, end_at TEXT NOT NULL, party_size INTEGER NOT NULL CHECK(party_size BETWEEN 1 AND 20), status TEXT NOT NULL DEFAULT 'booked' CHECK(status IN ('booked','cancelled','attended','no_show')), CHECK(end_at>start_at));
CREATE INDEX idx_booking_overlap ON reservations(table_id,status,start_at,end_at);
CREATE INDEX idx_user_history ON reservations(user_id,start_at DESC);
CREATE TABLE attendance_records(reservation_id INTEGER PRIMARY KEY REFERENCES reservations(id), outcome TEXT NOT NULL CHECK(outcome IN ('attended','no_show')), recorded_by INTEGER NOT NULL REFERENCES users(id), recorded_at TEXT NOT NULL);
CREATE TABLE risk_profiles(user_id INTEGER PRIMARY KEY REFERENCES users(id), completed INTEGER NOT NULL, no_shows INTEGER NOT NULL, flagged INTEGER NOT NULL CHECK(flagged IN (0,1)), updated_at TEXT NOT NULL);
CREATE TRIGGER booking_capacity BEFORE INSERT ON reservations WHEN NEW.party_size>(SELECT capacity FROM dining_tables WHERE id=NEW.table_id) BEGIN SELECT RAISE(ABORT,'Table capacity exceeded'); END;
CREATE TRIGGER booking_overlap BEFORE INSERT ON reservations WHEN NEW.status='booked' AND EXISTS(SELECT 1 FROM reservations WHERE table_id=NEW.table_id AND status IN ('booked','attended','no_show') AND start_at<NEW.end_at AND end_at>NEW.start_at) BEGIN SELECT RAISE(ABORT,'Table already booked'); END;
PRAGMA user_version=2;
