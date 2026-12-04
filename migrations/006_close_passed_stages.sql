-- A result of Fit (GAMCA medical) or Pass (skill test) now closes the stage by itself. Stages saved earlier with
-- that result but still open are closed here the same way: the open attempt becomes done, the stage is done on
-- its date, and the file's current stage moves on. (No WhatsApp messages are queued for these old ones.)
CREATE TEMP TABLE passed ON COMMIT DROP AS
SELECT id, file_id, data
FROM file_services
WHERE status NOT IN ('done', 'cancelled')
  AND ((service = 'medical' AND data->>'result' = 'Fit') OR (service = 'skill_test' AND data->>'result' = 'Pass'));

UPDATE stage_attempts a SET status = 'done', result = p.data->>'result'
FROM passed p WHERE a.file_service_id = p.id AND a.status = 'scheduled';

UPDATE file_services fs SET status = 'done', updated_at = now(),
       done_on = CASE WHEN p.data->>'date' ~ '^\d{4}-\d{2}-\d{2}$' THEN (p.data->>'date')::date ELSE current_date END
FROM passed p WHERE fs.id = p.id;

UPDATE files f SET updated_at = now(), current_stage = coalesce(
        (SELECT s.service FROM file_services s WHERE s.file_id = f.id AND s.status NOT IN ('done', 'cancelled')
         ORDER BY s.sort_order LIMIT 1), 'ready')
WHERE f.id IN (SELECT file_id FROM passed) AND f.status NOT IN ('departed', 'cancelled');
