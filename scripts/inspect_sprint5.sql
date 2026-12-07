-- Demonstration of persisted Sprint 5 data. SELECT only, application #1.
-- This file works both in psql and in pgAdmin Query Tool.
-- To inspect a different application, replace WHERE a.id = 1 in the 3 queries.
BEGIN READ ONLY;
SET LOCAL TIME ZONE 'Asia/Almaty';

-- 1. Confirm which database/server is being inspected (NOT the test database).
SELECT current_database() AS database_name,
       inet_server_addr() AS server_address,
       inet_server_port() AS server_port,
       current_setting('transaction_read_only') AS read_only;

-- 2. The application and its relation to an account and a program.
SELECT a.id AS application_id,
       a.user_id,
       u.username,
       p.code AS program_code,
       a.ent_score,
       a.financing_plan,
       a.status,
       to_char(a.submitted_at, 'DD.MM.YYYY HH24:MI:SS') AS submitted_almaty
FROM applications a
JOIN users u ON u.id = a.user_id
JOIN programs p ON p.id = a.program_id
WHERE a.id = 1;

-- 3. Files attached to this application. File contents live in instance/uploads.
-- OR EXISTS includes both legacy direct links and the reusable document links.
SELECT a.id AS application_id,
       d.id AS document_id,
       d.doc_type,
       d.original_filename,
       d.file_size AS bytes,
       d.status AS document_status
FROM applications a
JOIN documents d ON d.user_id = a.user_id
    AND (d.application_id = a.id OR EXISTS (
        SELECT 1 FROM application_document_links l
        WHERE l.application_id = a.id AND l.document_id = d.id
    ))
WHERE a.id = 1
ORDER BY d.id;

-- 4. The event written in the SAME transaction as the application submission.
SELECT e.id AS event_id,
       e.application_id,
       e.status,
       to_char(e.occurred_at, 'DD.MM.YYYY HH24:MI:SS') AS event_almaty,
       u.username AS submitted_by
FROM application_status_events e
JOIN applications a ON a.id = e.application_id
LEFT JOIN users u ON u.id = e.actor_id
WHERE a.id = 1
ORDER BY e.occurred_at, e.id;

COMMIT;

