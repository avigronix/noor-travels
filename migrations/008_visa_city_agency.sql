-- Where the visa is stamped (Delhi / Mumbai) and which agency handles it (Alif / Siddique / Ellroy), chosen at
-- registration. The stamping and contract stages use the same agency list.
ALTER TABLE files ADD COLUMN IF NOT EXISTS visa_city text CHECK (visa_city IN ('Delhi', 'Mumbai'));
ALTER TABLE files ADD COLUMN IF NOT EXISTS agency text;

-- old stage values → the short agency names used from now on
UPDATE file_services SET data = jsonb_set(data, '{agency}', '"Alif"')
WHERE service IN ('stamping', 'contract') AND data->>'agency' ILIKE 'Alif%';
UPDATE file_services SET data = jsonb_set(data, '{agency}', '"Siddique"')
WHERE service IN ('stamping', 'contract') AND (data->>'agency' ILIKE 'Siddiq%' OR data->>'agency' ILIKE '%SQT%');

-- files registered before this: take the agency from their stamping stage
UPDATE files f SET agency = s.data->>'agency'
FROM file_services s
WHERE s.file_id = f.id AND s.service = 'stamping' AND f.agency IS NULL
  AND s.data->>'agency' IN ('Alif', 'Siddique', 'Ellroy');
