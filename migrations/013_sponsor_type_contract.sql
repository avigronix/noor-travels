-- Office rule (2026-12-05): an employment contract (agreement) is needed only when the visa sponsor is a company.
-- The visa form already asked "Individual / Company" but it was not saved – it is now kept on the sponsor.
ALTER TABLE sponsors ADD COLUMN IF NOT EXISTS sponsor_type text CHECK (sponsor_type IN ('Individual', 'Company'));

-- Existing sponsors: the default name the form gave, else the Saudi ID itself
-- (Saudi national ID starts with 1, Iqama with 2, a company's unified number with 7).
UPDATE sponsors SET sponsor_type = CASE
        WHEN name ILIKE 'company' THEN 'Company'
        WHEN name ILIKE 'individual' THEN 'Individual'
        WHEN country = 'Saudi Arabia' AND sponsor_no ~ '^7\d{9}$' THEN 'Company'
        WHEN country = 'Saudi Arabia' AND sponsor_no ~ '^[12]\d{9}$' THEN 'Individual'
    END
WHERE sponsor_type IS NULL;

-- Running work files with a visa: a pending contract stage goes for an individual sponsor (nothing done on it),
-- and a company sponsor gets the stage (agency from registration). Done stages stay as they are.
CREATE TEMP TABLE contract_fix (file_id int, action text) ON COMMIT DROP;

INSERT INTO contract_fix
SELECT s.file_id, 'remove' FROM file_services s
JOIN files f ON f.id = s.file_id JOIN visas v ON v.id = f.visa_id JOIN sponsors sp ON sp.id = v.sponsor_id
WHERE s.service = 'contract' AND s.status IN ('pending', 'cancelled') AND f.status = 'active' AND f.visa_type = 'work'
  AND sp.sponsor_type = 'Individual' AND NOT EXISTS (SELECT 1 FROM stage_attempts a WHERE a.file_service_id = s.id);

DELETE FROM charges WHERE kind = 'cost' AND file_service_id IN
    (SELECT s.id FROM file_services s JOIN contract_fix x ON x.file_id = s.file_id AND x.action = 'remove' WHERE s.service = 'contract');
DELETE FROM file_services s USING contract_fix x WHERE x.file_id = s.file_id AND x.action = 'remove' AND s.service = 'contract';

INSERT INTO contract_fix
SELECT f.id, 'add' FROM files f JOIN visas v ON v.id = f.visa_id JOIN sponsors sp ON sp.id = v.sponsor_id
WHERE f.status = 'active' AND f.visa_type = 'work' AND sp.sponsor_type = 'Company'
  AND NOT EXISTS (SELECT 1 FROM file_services s WHERE s.file_id = f.id AND s.service = 'contract');

INSERT INTO file_services (file_id, service, sort_order, data)
SELECT f.id, 'contract', 8, CASE WHEN f.agency IS NOT NULL THEN jsonb_build_object('agency', f.agency) ELSE '{}'::jsonb END
FROM files f JOIN contract_fix x ON x.file_id = f.id AND x.action = 'add';

INSERT INTO audit_log (user_id, action, entity, entity_id, details)
SELECT NULL, CASE WHEN action = 'add' THEN 'add_service' ELSE 'remove_service' END, 'file', file_id,
       jsonb_build_object('service', 'contract', 'reason', CASE WHEN action = 'add' THEN 'Company sponsor – agreement needed'
                                                                 ELSE 'Individual sponsor – no agreement' END)
FROM contract_fix;

-- package total of the touched files = their charges again (as routes/files.py _sync_charges does)
UPDATE files f SET package_total = (SELECT coalesce(sum(amount * (1 + gst_rate / 100)), 0) FROM charges ch
                                    WHERE ch.file_id = f.id AND ch.kind IN ('service_charge', 'cost', 'ticket'))
WHERE f.id IN (SELECT file_id FROM contract_fix);

UPDATE files f SET current_stage = x.stage
FROM (SELECT f2.id, coalesce((SELECT s.service FROM file_services s WHERE s.file_id = f2.id AND s.status NOT IN ('done', 'cancelled')
                               ORDER BY s.sort_order LIMIT 1), 'ready') AS stage
      FROM files f2 WHERE f2.id IN (SELECT file_id FROM contract_fix)) x
WHERE f.id = x.id AND f.current_stage IS DISTINCT FROM x.stage;
