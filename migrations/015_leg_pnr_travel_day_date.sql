-- 1. Each flight of a ticket keeps its own PNR (two airlines = two PNRs). Old tickets: every leg gets the ticket's PNR.
ALTER TABLE ticket_legs ADD COLUMN IF NOT EXISTS pnr text;
UPDATE ticket_legs l SET pnr = t.pnr FROM ticket_bookings t WHERE t.id = l.booking_id AND l.pnr IS NULL AND t.pnr IS NOT NULL;

-- 2. The travel-day message names the date, so it can never read as "today" on another day.
UPDATE message_templates
SET body_en = 'Dear {name}, today ({date}) is your flight {route} (PNR {pnr}). Carry: passport, ticket, visa copy, contract. Have a safe journey!'
WHERE trigger = 'travel_day'
  AND body_en = 'Dear {name}, today is your flight {route} (PNR {pnr}). Carry: passport, ticket, visa copy, contract. Have a safe journey!';
