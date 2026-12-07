-- Run individual SELECT statements in pgAdmin Query Tool.
-- Use sdu_sprint5 on localhost:55435. All statements are read-only.
-- Change application ID 1 to the number shown on the website when needed.

-- Figure 1: confirm the database and server.
SELECT current_database() AS database_name,
       inet_server_addr() AS host, inet_server_port() AS port;

-- Figure 2: tables. Password hashes and IINs are deliberately not selected.
SELECT table_name FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name;

-- Figure 3: application saved by the website.
SELECT a.id, u.username, a.status,
       to_char(a.submitted_at AT TIME ZONE 'Asia/Almaty',
               'DD.MM.YYYY HH24:MI:SS') AS sent_at
FROM applications a JOIN users u ON u.id = a.user_id
WHERE a.id = 1;

-- Figure 4: relationship to the selected program.
SELECT a.id AS application_id, a.user_id, a.program_id,
       p.code, a.ent_score, a.financing_plan
FROM applications a JOIN programs p ON p.id = a.program_id
WHERE a.id = 1;

-- Figure 5: the three uploaded documents, including legacy direct links.
SELECT d.id, d.doc_type, d.original_filename, d.file_size
FROM applications a JOIN documents d ON d.user_id = a.user_id
 AND (d.application_id = a.id OR EXISTS (
   SELECT 1 FROM application_document_links l
   WHERE l.application_id = a.id AND l.document_id = d.id))
WHERE a.id = 1 ORDER BY d.id;

-- Figure 6: the event committed together with submission.
SELECT e.application_id, e.status,
       to_char(e.occurred_at AT TIME ZONE 'Asia/Almaty',
               'DD.MM.YYYY HH24:MI:SS') AS event_at,
       u.username AS actor
FROM application_status_events e
LEFT JOIN users u ON u.id = e.actor_id
WHERE e.application_id = 1 ORDER BY e.occurred_at, e.id;

-- Figure 7: roles stored in the database.
SELECT id, username, role FROM users
WHERE username IN ('demo_applicant', 'demo_officer')
ORDER BY id;

-- After a NEW submission, find its ID without changing anything.
SELECT a.id, p.code, a.status, a.submitted_at
FROM applications a JOIN users u ON u.id = a.user_id
JOIN programs p ON p.id = a.program_id
WHERE u.username = 'demo_applicant' ORDER BY a.id DESC;
