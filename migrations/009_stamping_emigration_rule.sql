-- Office rule (2026-12-04), see common/stages.py auto_services / ticket_block:
--   * a work visa file with VFS always has Visa stamping after it (the stamped visa number proves the work is done);
--   * an ECR passport also needs Emigration – no ticket before it.
-- Running files (status 'active') made before the rule get the missing stages as pending. Departed and
-- cancelled files are history and are left as they are. sort_order follows common/stages.py ORDER
-- (stamping 7, emigration 9).

-- 1. Visa stamping after VFS (the agency chosen at registration is filled in)
INSERT INTO file_services (file_id, service, sort_order, data)
SELECT f.id, 'stamping', 7,
       CASE WHEN f.agency IS NOT NULL THEN jsonb_build_object('agency', f.agency) ELSE '{}'::jsonb END
FROM files f
WHERE f.status = 'active' AND f.visa_type = 'work'
  AND EXISTS (SELECT 1 FROM file_services s WHERE s.file_id = f.id AND s.service = 'vfs' AND s.status <> 'cancelled')
  AND NOT EXISTS (SELECT 1 FROM file_services s WHERE s.file_id = f.id AND s.service = 'stamping');

-- 2. Emigration for ECR passports (files that have stamping or a ticket stage)
INSERT INTO file_services (file_id, service, sort_order)
SELECT f.id, 'emigration', 9
FROM files f JOIN customers c ON c.id = f.customer_id
WHERE f.status = 'active' AND f.visa_type = 'work' AND c.ecr = 'ECR'
  AND EXISTS (SELECT 1 FROM file_services s WHERE s.file_id = f.id AND s.service IN ('stamping', 'ticket') AND s.status <> 'cancelled')
  AND NOT EXISTS (SELECT 1 FROM file_services s WHERE s.file_id = f.id AND s.service = 'emigration');

-- 3. current_stage of the running files again = first stage not done (as refresh_file_stage does)
UPDATE files f SET current_stage = coalesce(
        (SELECT s.service FROM file_services s WHERE s.file_id = f.id AND s.status NOT IN ('done', 'cancelled')
         ORDER BY s.sort_order LIMIT 1), 'ready'), updated_at = now()
WHERE f.status = 'active' AND f.visa_type = 'work';

-- 4. one line per touched file in the activity log
INSERT INTO audit_log (user_id, action, entity, entity_id, details)
SELECT NULL, 'add_service', 'file', s.file_id, jsonb_build_object('service', s.service, 'reason', 'Office rule: stamping after VFS, emigration for ECR')
FROM file_services s
WHERE s.service IN ('stamping', 'emigration') AND s.created_at = now();     -- rows added by this migration (same transaction time)
