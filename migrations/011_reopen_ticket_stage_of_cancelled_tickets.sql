-- Fix (2026-12-05): cancelling a ticket on the ticket desk left the file's Ticket stage "done".
-- Running files whose every linked ticket is cancelled get their Ticket stage opened again, so a new ticket
-- is booked before departure. (routes/tickets.py _link_file now does this at the time of cancelling.)
WITH reopened AS (
    UPDATE file_services s SET status = 'pending', done_on = NULL, updated_at = now()
    FROM files f
    WHERE s.file_id = f.id AND s.service = 'ticket' AND s.status = 'done' AND f.status = 'active'
      AND EXISTS (SELECT 1 FROM ticket_bookings t WHERE t.file_id = f.id)
      AND NOT EXISTS (SELECT 1 FROM ticket_bookings t WHERE t.file_id = f.id AND t.status <> 'cancelled')
    RETURNING s.file_id
)
INSERT INTO audit_log (user_id, action, entity, entity_id, details)
SELECT NULL, 'stage_reopened', 'file', file_id, '{"service": "ticket", "reason": "Linked ticket was cancelled"}'::jsonb
FROM reopened;

-- current_stage again = first stage not done, only where it changed (updated_at of other files untouched)
UPDATE files f SET current_stage = x.stage
FROM (SELECT f2.id, coalesce((SELECT s.service FROM file_services s WHERE s.file_id = f2.id AND s.status NOT IN ('done', 'cancelled')
                               ORDER BY s.sort_order LIMIT 1), 'ready') AS stage
      FROM files f2 WHERE f2.status = 'active') x
WHERE f.id = x.id AND f.current_stage IS DISTINCT FROM x.stage;
