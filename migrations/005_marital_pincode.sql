-- Married / Unmarried on the customer (registration form, customer edit)
ALTER TABLE customers ADD COLUMN IF NOT EXISTS marital_status text
    CHECK (marital_status IN ('Married', 'Unmarried'));

-- PIN code → district + state, filled on first use from India Post's free public PIN directory and kept
-- here so the same PIN is answered instantly (and offline) next time.
CREATE TABLE IF NOT EXISTS pincodes (
    pin         char(6) PRIMARY KEY,
    district    text NOT NULL,
    state       text NOT NULL,
    fetched_at  timestamptz NOT NULL DEFAULT now()
);
