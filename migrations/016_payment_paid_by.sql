-- 016: who handed over the money (Dec 2026, owner's request) – the customer, or e.g. father / brother / reference.
-- Empty = the customer. Shown on the receipt; typed on the registration / edit form ("Received from").
ALTER TABLE payments ADD COLUMN IF NOT EXISTS paid_by text;
