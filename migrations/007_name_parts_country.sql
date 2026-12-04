-- Ticket desk passengers: first name and last name (or father's name when there is no surname) kept apart for
-- airline bookings, plus the country of the address. customers.name stays the full name used everywhere.
ALTER TABLE customers ADD COLUMN IF NOT EXISTS first_name text;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS last_name text;
ALTER TABLE customers ADD COLUMN IF NOT EXISTS country text;
