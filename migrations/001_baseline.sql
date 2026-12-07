-- Sprint 4 schema, for a NEW database. Does not replace existing data.
CREATE TABLE IF NOT EXISTS users (
    id SERIAL PRIMARY KEY, username VARCHAR NOT NULL UNIQUE,
    password VARCHAR NOT NULL, iin VARCHAR UNIQUE
);
CREATE TABLE IF NOT EXISTS programs (
    id SERIAL PRIMARY KEY, code VARCHAR NOT NULL, name VARCHAR NOT NULL,
    degree VARCHAR, duration VARCHAR, ects INTEGER, grant_score INTEGER,
    paid_score INTEGER, language VARCHAR, description TEXT, directions TEXT,
    skills TEXT, career TEXT, disciplines TEXT
);
CREATE TABLE IF NOT EXISTS applications (
    id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    program_id INTEGER NOT NULL REFERENCES programs(id) ON DELETE CASCADE,
    status VARCHAR NOT NULL DEFAULT 'Draft',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ent_score INTEGER, profile_subjects VARCHAR, financing_plan VARCHAR,
    UNIQUE (user_id, program_id)
);
CREATE TABLE IF NOT EXISTS documents (
    id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    application_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
    doc_type VARCHAR NOT NULL, original_filename VARCHAR NOT NULL,
    stored_filename VARCHAR NOT NULL UNIQUE, content_type VARCHAR NOT NULL,
    file_size INTEGER NOT NULL, status VARCHAR NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'approved', 'rejected')),
    uploaded_at TIMESTAMP NOT NULL DEFAULT (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')
);
CREATE TABLE IF NOT EXISTS application_document_links (
    application_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    PRIMARY KEY (application_id, document_id)
);
