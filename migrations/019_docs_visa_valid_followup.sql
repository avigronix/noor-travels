-- Document checklist on each file, the "use visa before" date, and the enquiry call-back date.
ALTER TABLE files ADD COLUMN IF NOT EXISTS docs_received text[] NOT NULL DEFAULT '{}';   -- names from the checklist (common/stages.py doc_lists)
ALTER TABLE files ADD COLUMN IF NOT EXISTS visa_valid_until date;   -- empty = Visa Done date + 90 days
ALTER TABLE enquiries ADD COLUMN IF NOT EXISTS follow_up_on date;   -- empty = new: today, follow-up: 2 days after the last update
CREATE INDEX IF NOT EXISTS enquiries_open_idx ON enquiries (follow_up_on) WHERE status IN ('new', 'follow_up');
