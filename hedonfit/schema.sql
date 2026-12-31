-- Run in Supabase Dashboard -> SQL Editor. Safe to re-run, including over the earlier version.
CREATE TABLE IF NOT EXISTS hedonfit_appointments (
    id TEXT PRIMARY KEY,
    client_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    date TEXT NOT NULL,
    time TEXT,
    occasion TEXT,
    budget INTEGER,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL
);
ALTER TABLE hedonfit_appointments
    ADD COLUMN IF NOT EXISTS seat INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS notes TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS source TEXT NOT NULL DEFAULT 'voice_agent',  -- voice_agent | dashboard
    ADD COLUMN IF NOT EXISTS call_type TEXT NOT NULL DEFAULT '',          -- inbound | outbound | browser | manual
    ADD COLUMN IF NOT EXISTS cancelled_by TEXT,
    ADD COLUMN IF NOT EXISTS hidden BOOLEAN NOT NULL DEFAULT FALSE,
    ADD COLUMN IF NOT EXISTS reminder_state TEXT NOT NULL DEFAULT '',     -- set | requested | done | missed | not_possible
    ADD COLUMN IF NOT EXISTS reminder_time TEXT,
    ADD COLUMN IF NOT EXISTS reminder_at TEXT,
    ADD COLUMN IF NOT EXISTS confirm_state TEXT NOT NULL DEFAULT '',      -- requested | done | missed
    ADD COLUMN IF NOT EXISTS confirm_tries INTEGER NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS confirm_at TEXT;

-- One client per seat per slot. "Clients per time slot" sets how many seats there are.
DROP INDEX IF EXISTS hedonfit_one_booking_per_slot;
CREATE UNIQUE INDEX IF NOT EXISTS hedonfit_one_booking_per_seat
    ON hedonfit_appointments (date, time, seat)
    WHERE status IN ('booked', 'confirmed', 'visited') AND NOT hidden;
CREATE INDEX IF NOT EXISTS hedonfit_by_phone ON hedonfit_appointments (phone);
CREATE INDEX IF NOT EXISTS hedonfit_by_date ON hedonfit_appointments (date);

CREATE TABLE IF NOT EXISTS hedonfit_calls (
    id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,                 -- main | reminder | confirm
    direction TEXT NOT NULL,             -- inbound | outbound | browser
    phone TEXT NOT NULL DEFAULT '',
    name TEXT NOT NULL DEFAULT '',
    start_at TEXT NOT NULL,              -- UTC
    end_at TEXT NOT NULL,
    duration INTEGER NOT NULL DEFAULT 0,
    summary TEXT NOT NULL DEFAULT '',
    low_budget INTEGER,
    transcript JSONB NOT NULL DEFAULT '[]',
    recording_path TEXT,
    booked_ids JSONB NOT NULL DEFAULT '[]',
    appointment_id TEXT,                 -- the booking a reminder/confirmation call was about
    transferred BOOLEAN NOT NULL DEFAULT FALSE,
    hidden BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE INDEX IF NOT EXISTS hedonfit_calls_by_start ON hedonfit_calls (start_at);

CREATE TABLE IF NOT EXISTS hedonfit_contacts (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS hedonfit_settings (
    key TEXT PRIMARY KEY,
    value JSONB NOT NULL
);

-- Client data: block the public (anon) key. The backend uses service_role.
ALTER TABLE hedonfit_appointments ENABLE ROW LEVEL SECURITY;
ALTER TABLE hedonfit_calls        ENABLE ROW LEVEL SECURITY;
ALTER TABLE hedonfit_contacts     ENABLE ROW LEVEL SECURITY;
ALTER TABLE hedonfit_settings     ENABLE ROW LEVEL SECURITY;
GRANT ALL ON hedonfit_appointments, hedonfit_calls, hedonfit_contacts, hedonfit_settings TO service_role;

-- Private bucket for call recordings.
INSERT INTO storage.buckets (id, name, public)
VALUES ('hedonfit-recordings', 'hedonfit-recordings', FALSE)
ON CONFLICT (id) DO NOTHING;
