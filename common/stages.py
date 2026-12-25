"""Visa-file services and stages – the one place that knows their fields, order and rules.

Used by routes/files.py (form, detail, mark done), appointments, dashboard, portal and messages.
Field tuples: (key, label, type or list of options, placeholder). SRS 5.3 + docs/design/NewFile.dc.html.
"""
from datetime import date, datetime, time, timedelta

from common.airports import airport_code
from common.db import audit, fetch_all, fetch_one, insert

CITIES = ["", "Lucknow", "Patna", "Delhi", "Mumbai", "Ranchi", "Other"]
# States offered on customer forms (a PIN lookup adds any other state to the list in the browser)
STATES = ["Uttar Pradesh", "Bihar", "Jharkhand", "West Bengal", "Other"]
# Skill test centres the office uses most; anything else is "Other" (owner's list)
SKILL_CITIES = ["", "Lucknow", "Siwan", "Patna", "Hata", "Delhi", "Other"]
# Visa stamping: city and agency (chosen on the registration form, used by the stamping / contract stages)
VISA_CITIES = ["Delhi", "Mumbai"]
FILE_AGENCIES = ["Alif", "Siddique", "Ellroy"]
AGENCIES = [""] + FILE_AGENCIES + ["Other"]

# Process order (FR-2.4, FR-4.1). sort_order in file_services follows this list.
SERVICES = {
    "umrah": {
        "label": "Umrah package", "note": "Booked through a Saudi-licensed Umrah agent", "color": "bg-teal-500",
        "fields": [("agent", "Umrah agent", "text", "Agent name"), ("pkg", "Package", "text", "e.g. 15 days economy"),
                   ("hotel", "Hotels (Makkah / Madinah)", "text", ""), ("visa_no", "Umrah visa no.", "text", ""),
                   ("dep", "Departure date", "date", ""), ("ret", "Return date", "date", ""),
                   ("cost", "Package cost (₹)", "number", "")],
        "required": ["agent", "dep"],
    },
    "family": {
        "label": "Family visit details", "note": "Sponsor issues the MOFA reference slip in Saudi Arabia", "color": "bg-teal-500",
        "fields": [("sponsor", "Sponsor name", "text", ""), ("iqama", "Sponsor Iqama no.", "text", ""),
                   ("rel", "Relationship", ["", "Wife", "Son", "Daughter", "Father", "Mother", "Other"], ""),
                   ("slip", "MOFA reference slip no.", "text", "")],
        "required": ["sponsor", "slip"],
    },
    "medical": {
        "label": "GAMCA medical", "note": "Wafid (GAMCA) approved centre · fill the cost only if the office collects it", "color": "bg-teal-600",
        "fields": [("centre", "Medical centre", "text", "Type the centre name"),
                   ("city", "City", CITIES, ""), ("slip", "Wafid slip no.", "text", ""), ("date", "Date", "date", ""),
                   ("result", "Result", ["Pending", "Fit", "Unfit"], ""),
                   ("cost", "Cost (₹) – optional", "number", "Only if collected")],
        "required": ["centre", "date", "result"],
        "appointment": True, "fail": "Unfit", "pass": "Fit",
    },
    "skill_test": {
        "label": "Skill test", "note": "Skill Verification Program test in India", "color": "bg-orange-500",
        "fields": [("centre", "Test centre", "text", "e.g. Hala"), ("city", "City", SKILL_CITIES, ""),
                   ("trade", "Trade", "text", "Click to choose, or type"), ("date", "Date", "date", ""), ("time", "Time", "time", ""),
                   ("result", "Result", ["Pending", "Pass", "Fail"], ""), ("cost", "Cost (₹)", "number", "")],
        "required": ["centre", "date", "result"],
        "appointment": True, "fail": "Fail", "pass": "Pass",
    },
    "mofa": {
        "label": "MOFA", "note": "Mail for MOFA and MOFA application", "color": "bg-brand-blue",
        "fields": [("mail", "Mail for MOFA date", "date", ""), ("app", "MOFA application no.", "text", "e.g. 8028XXXXX")],
        "required": ["mail", "app"],
    },
    "vfs": {
        "label": "VFS appointment", "note": "Tasheer / VFS biometric", "color": "bg-brand-blue",
        "fields": [("city", "City", CITIES, ""), ("date", "Date", "date", ""), ("time", "Time", "time", ""),
                   ("ref", "Appointment no.", "text", "")],
        "required": ["date", "time"],            # only date + time are needed to mark VFS done
        "appointment": True, "needs": ["mofa"],
    },
    "stamping": {
        "label": "Visa stamping", "note": "Through the agency in Delhi or Mumbai · passport goes by courier", "color": "bg-brand-navy",
        "fields": [("agency", "Agency", AGENCIES, ""), ("sent", "Documents sent on", "date", ""),
                   ("courier", "Courier & tracking no.", "text", ""), ("done", "Visa done date", "date", ""),
                   ("visa_no", "Stamped visa no.", "text", "Visa no. stamped in the passport"),
                   ("cost", "Charge (₹)", "number", "")],
        # the stamped visa number is the proof that the whole visa work is finished
        "required": ["agency", "done", "visa_no"],
        "needs": ["medical", "skill_test", "mofa", "vfs"],
    },
    "contract": {
        "label": "Agreement", "note": "Agreement through the agency – company sponsor only", "color": "bg-brand-navy",
        "fields": [("agency", "Agency", AGENCIES, ""), ("date", "Date", "date", ""), ("cost", "Charge (₹)", "number", "")],
        "required": ["agency", "date"],
    },
    "emigration": {
        "label": "Emigration", "note": "eMigrate clearance – needed for ECR passports only", "color": "bg-green-600",
        "fields": [("app", "eMigrate application no.", "text", ""), ("date", "Clearance date", "date", "")],
        "required": ["app", "date"],
        "needs": ["stamping"],
    },
    "ticket": {
        "label": "Ticket", "note": "Booked through Akbar Travels or the airline", "color": "bg-brand-red",
        "fields": [("from", "From", "text", "LKO"), ("to", "To", "text", "RUH"), ("date", "Travel date", "date", ""),
                   ("airline", "Airline", "text", ""), ("supplier", "Booked through", ["Akbar Travels", "Airline website", "Other"], ""),
                   ("supplier_other", "Other – name", "text", "e.g. Sky Travels, Kasia"),
                   ("pnr", "PNR", "text", ""), ("cost", "Cost price (₹)", "number", ""), ("sell", "Selling price (₹)", "number", "")],
        "required": ["date", "pnr"],
    },
}
ORDER = list(SERVICES)
CHECKBOX_SERVICES = ["medical", "skill_test", "mofa", "vfs", "ticket"]     # shown as checkboxes (FR-2.2)
ALL_PROCESS = ["medical", "skill_test", "mofa", "vfs", "stamping", "contract", "emigration", "ticket"]
VISA_TYPES = [("work", "Work", "Job visa – full process"), ("umrah", "Umrah", "Pilgrimage package"),
              ("family", "Family", "Visit family in KSA"), ("tourist", "Tourist", "Tourist visit")]
FALLBACK_DEFAULTS = {"work": ALL_PROCESS, "umrah": ["umrah"],        # Umrah ticket only when the customer wants it
                     "family": ["family", "mofa", "vfs", "ticket"], "tourist": ["vfs", "ticket"]}

# Labels for files.current_stage values that are not services
STAGE_LABELS = {k: v["label"] for k, v in SERVICES.items()}
STAGE_LABELS.update({"registration": "Registration", "ready": "Ready to fly", "departed": "Departed",
                     "cancelled": "Cancelled", "umrah": "Umrah", "family": "Family visit"})

# What to carry, used in appointment messages and the customer portal (FR-12.2)
DOCUMENTS = {
    "medical": "original passport, 2 photos, Wafid slip",
    "skill_test": "original passport, test slip, trade certificate if any",
    "vfs": "original passport, medical report, VFS appointment letter",
    "mofa": "passport copy, photos",
    "umrah": "passport, white-background photos, vaccination card",
    "family": "passport, 2 white-background photos, MOFA slip, sponsor Iqama copy",
}


def auto_services(visa_type, ecr, ticked, sponsor_type=None, has_contract=False):
    """Work visa: Visa stamping always follows VFS, an ECR passport needs Emigration before the ticket, and the
    agreement (contract stage) is only for a company sponsor – added once a company visa is attached.
    No visa yet (sponsor not known): a contract stage the file already has stays; a new file gets none."""
    keep = visa_type == "work" and (sponsor_type == "Company" or (sponsor_type is None and has_contract))
    out = [s for s in ticked if s != "contract" or keep]
    if keep and "contract" not in out:
        out.append("contract")
    if visa_type == "work":
        if "vfs" in out and "stamping" not in out:
            out.append("stamping")
        if ecr == "ECR" and ("stamping" in out or "ticket" in out) and "emigration" not in out:
            out.append("emigration")
    return out


def sponsor_type_of(file_id):
    """'Company' / 'Individual' for the visa attached to a file, None when no visa or not known."""
    r = fetch_one("""SELECT sp.sponsor_type FROM files f JOIN visas v ON v.id = f.visa_id JOIN sponsors sp ON sp.id = v.sponsor_id
                     WHERE f.id = %s""", (file_id,))
    return r["sponsor_type"] if r else None


def sync_contract(conn, file_id, user_id):
    """After a visa is attached: company sponsor → the contract stage is there; individual → a contract stage with
    nothing done on it goes. Returns 'added', 'removed' or None. Runs in the caller's transaction."""
    r = conn.execute("""SELECT f.visa_type, f.agency, sp.sponsor_type,
                               (SELECT s.id FROM file_services s WHERE s.file_id = f.id AND s.service = 'contract' LIMIT 1) AS sid,
                               (SELECT s.status FROM file_services s WHERE s.file_id = f.id AND s.service = 'contract' LIMIT 1) AS st
                        FROM files f JOIN visas v ON v.id = f.visa_id JOIN sponsors sp ON sp.id = v.sponsor_id
                        WHERE f.id = %s""", (file_id,)).fetchone()
    if not r or r["visa_type"] != "work":
        return None
    if r["sponsor_type"] == "Company" and not r["sid"]:
        from psycopg.types.json import Jsonb
        insert("file_services", {"file_id": file_id, "service": "contract", "sort_order": ORDER.index("contract") + 1,
                                 "data": Jsonb({"agency": r["agency"]} if r["agency"] else {})}, conn=conn)
        return "added"
    if r["sponsor_type"] == "Individual" and r["sid"] and r["st"] in ("pending", "cancelled"):
        conn.execute("DELETE FROM charges WHERE file_service_id = %s", (r["sid"],))
        conn.execute("DELETE FROM file_services WHERE id = %s", (r["sid"],))
        conn.execute("""UPDATE files SET package_total = (SELECT coalesce(sum(amount * (1 + gst_rate / 100)), 0) FROM charges
                        WHERE file_id = %s AND kind IN ('service_charge', 'cost', 'ticket')) WHERE id = %s""", (file_id, file_id))
        return "removed"
    return None


def sync_emigration(conn, customer_id):
    """The customer's passport type changed (ECR / ECNR): running work files follow – ECR gets the Emigration stage
    (no ticket before it), ECNR loses an Emigration stage nothing was done on. Returns the files changed."""
    changed = []
    for f in conn.execute("""SELECT f.id, c.ecr,
                                    (SELECT s.id FROM file_services s WHERE s.file_id = f.id AND s.service = 'emigration') AS sid,
                                    (SELECT s.status FROM file_services s WHERE s.file_id = f.id AND s.service = 'emigration') AS st
                             FROM files f JOIN customers c ON c.id = f.customer_id
                             WHERE f.customer_id = %s AND f.status = 'active' AND f.visa_type = 'work' LIMIT 20""", (customer_id,)).fetchall():
        if f["ecr"] == "ECR" and not f["sid"]:
            insert("file_services", {"file_id": f["id"], "service": "emigration", "sort_order": ORDER.index("emigration") + 1}, conn=conn)
            changed.append((f["id"], "add_service"))
        elif f["ecr"] == "ECNR" and f["sid"] and f["st"] == "pending":
            conn.execute("DELETE FROM charges WHERE file_service_id = %s", (f["sid"],))
            conn.execute("DELETE FROM file_services WHERE id = %s", (f["sid"],))
            changed.append((f["id"], "remove_service"))
        if changed and changed[-1][0] == f["id"]:
            refresh_file_stage(conn, f["id"])
    return changed


def ticket_block(file_id):
    """ECR passport on a work visa: no ticket until Emigration is done. Returns the reason, or None."""
    r = fetch_one("""SELECT f.visa_type, c.ecr,
                            (SELECT s.status FROM file_services s WHERE s.file_id = f.id AND s.service = 'emigration' LIMIT 1) AS emig
                     FROM files f JOIN customers c ON c.id = f.customer_id WHERE f.id = %s""", (file_id,))
    if r and r["visa_type"] == "work" and r["ecr"] == "ECR" and r["emig"] != "done":
        return "ECR passport – the ticket can be booked only after Emigration is done."
    return None


def stage_label(key):
    return STAGE_LABELS.get(key or "", (key or "—").replace("_", " ").title())


def default_services(visa_type, country="Saudi Arabia"):
    """Services pre-ticked for a visa type, from template_stages (FR-2.3, FR-9.2)."""
    rows = fetch_all(
        "SELECT service FROM template_stages WHERE country = %s AND visa_type = %s AND default_on"
        " ORDER BY sort_order LIMIT 20", (country, visa_type))
    return [r["service"] for r in rows] or FALLBACK_DEFAULTS.get(visa_type, [])


def default_costs(visa_type, country="Saudi Arabia"):
    rows = fetch_all(
        "SELECT service, default_charge FROM template_stages WHERE country = %s AND visa_type = %s"
        " AND default_charge IS NOT NULL LIMIT 20", (country, visa_type))
    return {r["service"]: r["default_charge"] for r in rows}


def missing_fields(service, data):
    return [k for k in SERVICES[service].get("required", []) if str((data or {}).get(k, "")).strip() in ("", "Pending")]


def clean_section(service, form):
    """Pick this service's fields out of a submitted form (names like 'medical.date')."""
    data = {}
    for key, _label, kind, _ph in SERVICES[service]["fields"]:
        if f"{service}.{key}" not in form:      # field not on this form – keep the saved value
            continue
        v = (form.get(f"{service}.{key}") or "").strip()
        if kind == "number":
            v = "".join(ch for ch in v if ch.isdigit() or ch == ".")
        if key == "pnr":
            v = v.upper()
        if key in ("from", "to") and v:
            v = airport_code(v)           # 'lko', 'Lucknow' or 'LKO – Lucknow…' → 'LKO' (same as the ticket desk)
        data[key] = v
    return data


def to_date(v):
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(v) if v else None
    except ValueError:
        return None


def to_time(v):
    if isinstance(v, time):
        return v
    try:
        return datetime.strptime(v, "%H:%M").time() if v else None
    except ValueError:
        return None


def sync_attempt(conn, fs, data, user_id):
    """Keep stage_attempts in step with an appointment service's date (FR-4.7).

    No scheduled attempt yet and a date is set → attempt 1 (or next no.) is scheduled.
    A scheduled attempt whose date/time/city changed → it is cancelled ('re-appointment') and a NEW
    attempt row is added; the old row keeps its original date. Returns 'booked', 'changed' or None.
    """
    if not SERVICES[fs["service"]].get("appointment"):
        return None
    on_date, at_time = to_date(data.get("date")), to_time(data.get("time"))
    if not on_date:
        return None
    cur = conn.execute(
        "SELECT * FROM stage_attempts WHERE file_service_id = %s ORDER BY attempt_no DESC LIMIT 1",
        (fs["id"],)).fetchone()
    place = data.get("city") or None
    if cur and cur["status"] == "scheduled":
        if (cur["on_date"], cur["at_time"], cur["city"]) == (on_date, at_time, place):
            return None
        conn.execute("UPDATE stage_attempts SET status = 'cancelled', remarks = coalesce(remarks || ' · ', '')"
                     " || 'Re-appointment' WHERE id = %s AND status = 'scheduled'", (cur["id"],))
        kind = "changed"
    elif cur and cur["status"] == "done":
        return None
    else:
        kind = "booked"
    insert("stage_attempts", {
        "file_service_id": fs["id"], "attempt_no": (cur["attempt_no"] + 1) if cur else 1,
        "status": "scheduled", "city": place, "on_date": on_date, "at_time": at_time,
        "ref_no": data.get("slip") or data.get("ref") or None, "created_by": user_id,
    }, conn=conn)
    conn.execute("UPDATE file_services SET status = 'scheduled', updated_at = now() WHERE id = %s AND status IN ('pending', 'failed')", (fs["id"],))
    return kind


def refresh_file_stage(conn, file_id):
    """Recompute files.current_stage (denormalised for fast lists) after any stage change."""
    f = conn.execute("SELECT status FROM files WHERE id = %s", (file_id,)).fetchone()
    if f["status"] in ("departed", "cancelled"):
        stage = f["status"]
    else:
        row = conn.execute(
            "SELECT service FROM file_services WHERE file_id = %s AND status NOT IN ('done', 'cancelled')"
            " ORDER BY sort_order LIMIT 1", (file_id,)).fetchone()
        stage = row["service"] if row else "ready"
    conn.execute("UPDATE files SET current_stage = %s, updated_at = now() WHERE id = %s", (stage, file_id))
    return stage


def next_step(conn, file_id):
    row = conn.execute(
        "SELECT service FROM file_services WHERE file_id = %s AND status NOT IN ('done', 'cancelled')"
        " ORDER BY sort_order LIMIT 1", (file_id,)).fetchone()
    return stage_label(row["service"]) if row else "ticket and travel"


def setting(key, default=""):
    row = fetch_one("SELECT value FROM settings WHERE key = %s", (key,))
    return row["value"] if row else default


def series_of(visa_type):
    """Which paper register a number comes from: work visa files have the file register (4491, 4492 …);
    Umrah / family / tourist files share the ticket register with the ticket desk (owner, Dec 2026)."""
    return "file" if visa_type == "work" else "ticket"


SERIES_KEY = {"file": "next_file_serial", "ticket": "next_ticket_no"}


def take_file_serial(conn, wanted=None, series="file"):
    """Number for a new / renumbered file – or, with series="ticket", for a ticket or a non-work file (FR-1.1).
    `wanted` is a number typed on the form – e.g. an old paper-register file like #4480 – already checked as
    free. Without it (or when it equals the counter) the next automatic number is used, skipping any number
    already taken (by a file, and in the ticket register also by a ticket). The counter always stays ahead of
    every number given, so an automatic number can never clash. Runs inside the caller's transaction."""
    key = SERIES_KEY[series]
    row = conn.execute("SELECT value FROM settings WHERE key = %s FOR UPDATE", (key,)).fetchone()
    counter = int(row["value"])
    n = counter if wanted in (None, counter) else wanted
    if n == counter:
        while conn.execute("SELECT 1 FROM files WHERE serial_no = %s", (n,)).fetchone() or (
                series == "ticket" and conn.execute("SELECT 1 FROM ticket_bookings WHERE ticket_no = %s", (n,)).fetchone()):
            n += 1
    if n >= counter:
        conn.execute("UPDATE settings SET value = %s WHERE key = %s", (str(n + 1), key))
    return n




# ---------------------------------------------------------------- automatic passport place + departed (Dec 2026)

OFFICE_PLACES = ("office", "kasia office", "office, kasia")
# "Where is the passport now?" – one tap on the file page (owner, Dec 2026). Mumbai / Delhi follow the file's visa city.
PASSPORT_PLACES = ["Kasia office", "Lucknow office", "Mumbai office", "Delhi office", "With the customer"]
PASSPORT_BACK_DAYS = 7          # the agency sends the stamped passport back about a week after "Visa done"
PASSPORT_TRANSIT_DAYS = 5       # "On the way to …" with a courier longer than this → stuck (dashboard, file page)
PASSPORT_AWAY_DAYS = 15         # at an agency / with the courier for stamping longer than this → stuck

# Since when the passport is where it is (alias f): the latest courier entry, or the VFS date while it is
# "With the courier for visa stamping". Same rule as auto_update_file. %% because callers pass params.
PASSPORT_SINCE_SQL = """greatest(
    (SELECT max(coalesce(m.received_on, m.sent_on)) FROM courier_movements m WHERE m.file_id = f.id AND m.item = 'passport'),
    (SELECT (s.data->>'date')::date FROM file_services s WHERE s.file_id = f.id AND s.service = 'vfs'
       AND f.passport_location LIKE 'With the courier%%' AND s.data->>'date' ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$' LIMIT 1))"""
# Passports the office must track (alias f): not in the Kasia office and not with the customer. %% for params.
PASSPORT_OUT_SQL = "(f.status = 'active' AND f.passport_location <> 'Office' AND f.passport_location NOT LIKE 'With the customer%%')"
PASSPORT_STUCK_SQL = f"""({PASSPORT_OUT_SQL}
    AND {PASSPORT_SINCE_SQL} < current_date - CASE WHEN f.passport_location LIKE 'On the way%%'
                                                   THEN {PASSPORT_TRANSIT_DAYS} ELSE {PASSPORT_AWAY_DAYS} END)"""


def passport_stuck_days(place, since, today=None):
    """Days the passport has been stuck past its limit at `place` since `since` (0 = fine). File page warning."""
    if not since or not place or place == "Office" or place.startswith("With the customer"):
        return 0
    limit = PASSPORT_TRANSIT_DAYS if place.startswith("On the way") else PASSPORT_AWAY_DAYS
    days = ((today or date.today()) - since).days
    return days if days > limit else 0


# ---- passport expiry, visa "use before" date, document checklist ----

# Passport must be valid 6 months after travel (Gulf rule). Alias f (file) + c (customer). Travel = the next
# booked flight, else the expected travel date, else today.
PASSPORT_EXPIRY_SQL = """(f.status = 'active' AND c.passport_expiry < (coalesce(
    (SELECT min(t.travel_date) FROM ticket_bookings t WHERE t.file_id = f.id AND t.status = 'booked' AND t.travel_date >= current_date),
    f.expected_travel, current_date) + interval '6 months')::date)"""

VISA_VALID_DAYS = 90       # a stamped work visa must be used within 90 days – the exact date can be typed on the file
VISA_ALARM_DAYS = 30       # warn this many days before the visa's last day
VISA_LAST_DAY_SQL = f"coalesce(f.visa_valid_until, f.visa_done_on + {VISA_VALID_DAYS})"
# visa ends within 30 days (or has ended) and no ticket leaves on or before that day (alias f)
VISA_ENDING_SQL = f"""(f.status = 'active' AND {VISA_LAST_DAY_SQL} <= current_date + {VISA_ALARM_DAYS}
    AND NOT EXISTS (SELECT 1 FROM ticket_bookings t WHERE t.file_id = f.id AND t.status <> 'cancelled'
                    AND t.travel_date <= {VISA_LAST_DAY_SQL}))"""


def passport_expiry_warning(expiry, travel=None, today=None):
    """Text for the red / amber strip, or None. `travel` = next flight or expected travel date."""
    today = today or date.today()
    if not expiry:
        return None
    if expiry < today:
        return f"Passport EXPIRED on {expiry:%d %b %Y} – the customer needs a new passport."
    base = travel if travel and travel > today else today
    if expiry < base + timedelta(days=182):
        return (f"Passport expires on {expiry:%d %b %Y} – less than 6 months after "
                f"{'travel (' + base.strftime('%d %b %Y') + ')' if base != today else 'today'}. Gulf countries need 6 months.")
    return None


# Papers to collect, per visa type. The owner can change the list in Settings (one per line, key docs_<type>).
DOC_CHECKLIST = {
    "work": ["Original passport", "Photos (white background)", "Aadhaar card copy", "Trade / experience certificate"],
    "umrah": ["Original passport", "Photos (white background)", "Aadhaar card copy", "Vaccination card"],
    "family": ["Original passport", "Photos (white background)", "Aadhaar card copy", "Sponsor's Iqama copy",
               "Marriage / birth certificate"],
    "tourist": ["Original passport", "Photos (white background)", "Aadhaar card copy", "Bank statement"],
}


def doc_lists(conn=None):
    """{visa_type: [document, ...]} – Settings first, defaults otherwise. One query."""
    keys = [f"docs_{k}" for k in DOC_CHECKLIST]
    sql = "SELECT key, value FROM settings WHERE key = ANY(%s)"
    rows = conn.execute(sql, (keys,)).fetchall() if conn else fetch_all(sql, (keys,))
    saved = {r["key"][5:]: [x.strip()[:80] for x in r["value"].splitlines() if x.strip()][:15] for r in rows}
    return {k: saved.get(k) or v for k, v in DOC_CHECKLIST.items()}


def docs_missing(lists, visa_type, received):
    return [d for d in lists.get(visa_type, []) if d not in (received or [])]

# When the flight leaves: the first leg of a booked ticket. A leg saved without a time (midnight) counts as
# leaving at the end of that day, so the file is not closed in the morning of the travel day.
FLIGHT_SQL = """
    SELECT x.*, x.leaves_at <= now() AS gone FROM (
    SELECT min(CASE WHEN l.depart_at IS NULL THEN (t.travel_date + 1)::timestamp AT TIME ZONE 'Asia/Kolkata'
                    WHEN (l.depart_at AT TIME ZONE 'Asia/Kolkata')::time = '00:00' THEN l.depart_at + interval '1 day'
                    ELSE l.depart_at END) AS leaves_at,
           min(coalesce((l.depart_at AT TIME ZONE 'Asia/Kolkata')::date, t.travel_date)) AS leaves_on,
           min(l.depart_at) FILTER (WHERE (l.depart_at AT TIME ZONE 'Asia/Kolkata')::time <> '00:00') AS exact_at
    FROM ticket_bookings t LEFT JOIN ticket_legs l ON l.booking_id = t.id AND l.leg_no = 1
    WHERE t.file_id = %s AND t.status IN ('booked', 'travelled')) x
"""


def depart_file(conn, file_id):
    """Close a file as departed: its tickets whose date has come become 'travelled'."""
    conn.execute("UPDATE files SET status = 'departed', updated_at = now() WHERE id = %s AND status = 'active'", (file_id,))
    conn.execute("UPDATE ticket_bookings SET status = 'travelled', updated_at = now() WHERE file_id = %s"
                 " AND status = 'booked' AND travel_date <= current_date", (file_id,))
    refresh_file_stage(conn, file_id)


def auto_update_file(conn, file_id, today=None):
    """Where the passport is, worked out from dates the office already enters (FR-6.2), and Departed after the flight.

    Latest of these wins (a courier entry beats an automatic step on the same day):
      VFS appointment date          → with the courier for visa stamping
      courier sent / received       → on the way to … / that place
      'Visa done' date + 7 days     → back in the office, and the PASSPORT BACK stamp (FR-4.8) –
                                      only when no courier entry was made after 'Visa done'
      flight time has passed        → the file is marked departed when every stage is done (never again after the
                                      owner pressed 'Undo departed'); once departed, the passport is with the customer.
    Returns {"since", "flight_at", "exact"} for the file page."""
    today = today or date.today()
    f = conn.execute("SELECT id, status, visa_id, passport_location, passport_back_on FROM files WHERE id = %s",
                     (file_id,)).fetchone()
    if not f or f["status"] == "cancelled":
        return {}
    svc = {r["service"]: r["data"] or {} for r in conn.execute(
        "SELECT service, data FROM file_services WHERE file_id = %s AND status <> 'cancelled' LIMIT 20", (file_id,)).fetchall()}
    flight = conn.execute(FLIGHT_SQL, (file_id,)).fetchone()
    gone = bool(flight["gone"])

    events, manual = [], []          # (date, rank, place) – same day: automatic 0 < sent 1 < received 2 < flight 3
    for m in conn.execute("SELECT to_place, sent_on, received_on FROM courier_movements WHERE file_id = %s"
                          " AND item = 'passport' ORDER BY id LIMIT 100", (file_id,)).fetchall():
        manual.append((m["sent_on"], 1, f"On the way to {m['to_place']}"))
        if m["received_on"]:
            manual.append((m["received_on"], 2, "Office" if m["to_place"].lower() in OFFICE_PLACES else m["to_place"]))
    events += [e for e in manual if e[0] <= today]
    vfs_on = to_date(svc.get("vfs", {}).get("date"))
    if vfs_on and vfs_on <= today:
        agency = svc.get("stamping", {}).get("agency")
        events.append((vfs_on, 0, "With the courier for visa stamping" + (f" ({agency})" if agency else "")))
    done_on = to_date(svc.get("stamping", {}).get("done"))
    back_on = done_on + timedelta(days=PASSPORT_BACK_DAYS) if done_on else None
    auto_back = bool(back_on and back_on <= today and not any(d > done_on for d, _, _ in manual))
    if auto_back:
        events.append((back_on, 0, "Office"))
    # Departed first: the passport is "with the customer" only once the file has really closed as departed
    status = f["status"]
    if gone and status == "active" and f["visa_id"]:
        still_open = conn.execute("SELECT count(*) AS n FROM file_services WHERE file_id = %s"
                                  " AND status NOT IN ('done', 'cancelled')", (file_id,)).fetchone()["n"]
        undone = conn.execute("SELECT 1 FROM audit_log WHERE entity = 'file' AND entity_id = %s AND action = 'undo_departed'"
                              " LIMIT 1", (file_id,)).fetchone()
        if not still_open and not undone:
            depart_file(conn, file_id)
            audit(None, "auto_departed", "file", file_id, {"flight": flight["leaves_at"].isoformat()}, conn=conn)
            status = "departed"
    if gone and status == "departed":
        events.append((flight["leaves_on"], 3, "With the customer (travelled)"))

    since = None
    if events:
        # same date and rank: the entry made last wins (two hand-overs on one day → the second one)
        since, _, place = max(reversed(events), key=lambda e: (e[0], e[1]))
        if place != f["passport_location"]:
            conn.execute("UPDATE files SET passport_location = %s, updated_at = now() WHERE id = %s", (place, file_id))
    if auto_back and not f["passport_back_on"]:
        conn.execute("UPDATE files SET passport_back_on = %s WHERE id = %s", (back_on, file_id))
    return {"since": since, "flight_at": flight["exact_at"] or flight["leaves_on"], "exact": bool(flight["exact_at"])}
