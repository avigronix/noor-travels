-- Owner (2026-12-11): an Umrah file is often for the visa only – the ticket is taken only if the customer wants it,
-- so the Ticket service is no longer ticked by default for Umrah (staff tick it when needed).
UPDATE template_stages SET default_on = false WHERE visa_type = 'umrah' AND service = 'ticket';
