-- Balance message also for walk-in tickets: "your {item}" = "file 4492" or "ticket T-3453".
-- Only if the text is still the one from 017 (the owner has not changed it).
UPDATE message_templates
SET body_en = 'Dear {name}, your {item}: total {total}, received {received}, balance due {balance}. Please pay by {pay_to}. Thank you – Noor Travels Services.'
WHERE trigger = 'balance_due'
  AND body_en IN ('Dear {name}, your file {file_no}: total {total}, received {received}, balance due {balance}. Please pay by {pay_to}. Thank you – Noor Travels Services.',
                  'Dear {name}, balance due on file {file_no}: {balance}. Pay to {bank}. Thank you – Noor Travels Services.');
