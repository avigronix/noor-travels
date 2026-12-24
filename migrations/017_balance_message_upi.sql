-- Balance message: total / received / balance, and UPI first (most customers pay by UPI).
-- Only if the owner has not changed the text already.
UPDATE message_templates
SET body_en = 'Dear {name}, your file {file_no}: total {total}, received {received}, balance due {balance}. Please pay by {pay_to}. Thank you – Noor Travels Services.'
WHERE trigger = 'balance_due'
  AND body_en = 'Dear {name}, balance due on file {file_no}: {balance}. Pay to {bank}. Thank you – Noor Travels Services.';
