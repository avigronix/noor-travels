-- Office decision (2026-12-05):
--   * No GST on the service charge from now on. Files made before keep the GST already on their charge rows
--     (charges.gst_rate stays 18), so totals told to those customers do not change. Receipts are plain receipts.
--     The rate stays a setting (Settings → GST, cap & refunds) in case it is needed again.
--   * Skill test cost is typed by staff for each file – no pre-filled ₹10,000.
UPDATE settings SET value = '0' WHERE key = 'gst_rate';
UPDATE template_stages SET default_charge = NULL WHERE service = 'skill_test';
