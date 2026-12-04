-- Service charge in parts (Visa stamping, GAMCA fees, Skill test, Emigration charge, Others) – the sum stays in
-- files.service_charge, so GST, the cap, payments and refunds keep working on one number.
ALTER TABLE files ADD COLUMN IF NOT EXISTS service_charge_parts jsonb NOT NULL DEFAULT '{}'::jsonb;

-- GAMCA medical is paid by the customer straight to the medical centre: it is not part of the package.
UPDATE template_stages SET default_charge = NULL WHERE service = 'medical';

-- Take the medical cost lines off existing files and lower their cached package total by the same amount.
WITH removed AS (
    DELETE FROM charges ch
    USING file_services fs
    WHERE ch.file_service_id = fs.id AND ch.kind = 'cost' AND fs.service = 'medical'
    RETURNING ch.file_id, ch.amount * (1 + ch.gst_rate / 100) AS amt
), per_file AS (
    SELECT file_id, sum(amt) AS amt FROM removed GROUP BY file_id
)
UPDATE files f SET package_total = greatest(f.package_total - p.amt, 0)
FROM per_file p WHERE f.id = p.file_id;

UPDATE file_services SET cost = NULL, data = data - 'cost' WHERE service = 'medical';
