-- Additive, repeatable Sprint 5 migration. Existing accounts remain applicants.
ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR NOT NULL DEFAULT 'applicant'
    CHECK (role IN ('applicant', 'officer'));
ALTER TABLE applications ADD COLUMN IF NOT EXISTS submitted_at TIMESTAMPTZ;
CREATE TABLE IF NOT EXISTS application_status_events (
    id SERIAL PRIMARY KEY,
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    status VARCHAR NOT NULL,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS application_status_events_application_idx
    ON application_status_events (application_id, occurred_at, id);
CREATE INDEX IF NOT EXISTS applications_officer_queue_idx
    ON applications (status, submitted_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS application_document_links_document_idx
    ON application_document_links (document_id);
-- Make old direct document links visible to the Sprint 4 checklist, too.
INSERT INTO application_document_links (application_id, document_id)
    SELECT d.application_id, d.id FROM documents d
    JOIN applications a ON a.id = d.application_id AND a.user_id = d.user_id
    WHERE d.application_id IS NOT NULL
    ON CONFLICT DO NOTHING;
-- Do not invent submission dates for legacy non-draft rows.
