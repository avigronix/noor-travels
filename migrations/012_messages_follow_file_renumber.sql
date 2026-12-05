-- Fix (2026-12-05): when a file number was changed (e.g. 4489 → 4490), its messages kept the old number.
-- From now on routes/files.py rewrites the text of messages not sent yet. This fixes files renumbered before:
-- each renumber is in the audit log as details.serial_no = [old, new], replayed in order. Sent messages stay
-- as the customer received them.
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT a.entity_id AS file_id, a.details->'serial_no'->>0 AS old_no, a.details->'serial_no'->>1 AS new_no
    FROM audit_log a
    WHERE a.entity = 'file' AND a.action = 'update' AND jsonb_typeof(a.details->'serial_no') = 'array'
      AND EXISTS (SELECT 1 FROM files f WHERE f.id = a.entity_id)
    ORDER BY a.id
  LOOP
    UPDATE messages SET body = regexp_replace(body, '(file No\. |on file )' || r.old_no || '\M', '\1' || r.new_no, 'g')
    WHERE file_id = r.file_id AND status <> 'sent';
  END LOOP;
END $$;
