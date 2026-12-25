-- Birthday wish (jobs.py, 9 am on the customer's birthday) and festival greeting (owner prepares it on the Messages page).
INSERT INTO message_templates (trigger, title, body_en) VALUES
    ('birthday', 'Birthday wish',
     'Dear {name}, happy birthday! Wishing you good health, happiness and success. – Noor Travels Services, Kasia'),
    ('festival', 'Festival greeting',
     'Dear {name}, {greeting} – Noor Travels Services, Kasia')
ON CONFLICT (trigger) DO NOTHING;
