-- Sprint 6: decision notes and reversible program publishing controls.
ALTER TABLE application_status_events ADD COLUMN IF NOT EXISTS note TEXT;
ALTER TABLE programs ADD COLUMN IF NOT EXISTS is_active BOOLEAN NOT NULL DEFAULT TRUE;
CREATE INDEX IF NOT EXISTS programs_active_name_idx ON programs (is_active, name, id);
