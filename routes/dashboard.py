"""Dashboard – 'what needs doing today?' (SRS 5.10, FR-10.1–10.9). Designs: Dashboard.dc.html, MobileDashboard.dc.html.

Built to cost little: every block is a small indexed query with a LIMIT, all of them run on ONE pooled connection,
the numbers / money / charts come back in two queries, and today's and tomorrow's agenda come in one query so the
Today / Tomorrow switch needs no request at all. The sidebar badges reuse the counts from here (no extra query).
Staff see only their own files and never margin (FR-10.9).
"""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, Request

from common.auth import require_user
from common.db import transaction
from common.messages import IST
from common.money import BOOKING_BALANCE_SQL, FILE_BALANCE_SQL, due_totals_sql
from common.stages import (PASSPORT_EXPIRY_SQL, PASSPORT_SINCE_SQL, PASSPORT_STUCK_SQL, SERVICES, VISA_ENDING_SQL,
                           VISA_LAST_DAY_SQL, doc_lists, docs_missing)
from routes.enquiries import ENQ_CALL_ON_SQL, ENQ_DUE_SQL
from common.web import nav_counts, render

router = APIRouter(prefix="/app", tags=["dashboard"])
FLIGHT_DUE_DAYS = 7      # flight within a week and money still due → red card on top


@router.get("/nav-counts")
def badge_counts(user=Depends(require_user)):
    """Sidebar / tab-bar badges, polled by app.js once a minute while the tab is open (one tiny indexed query)."""
    c = nav_counts()
    return {"to_send": c["to_send"], "enquiries": c["enquiries"]}


@router.get("")
def dashboard(request: Request, day: str = "today", user=Depends(require_user)):
    staff = user["role"] == "staff"
    mine = "AND f.assigned_to = %(uid)s" if staff else ""
    today = date.today()
    p = {"uid": user["id"], "today": today, "tomorrow": today + timedelta(days=1)}
    stage_order = " ".join(f"WHEN '{k}' THEN {i}" for i, k in enumerate(SERVICES))

    with transaction() as conn:                       # one connection for the whole page
        one = lambda sql: conn.execute(sql, p).fetchone()      # noqa: E731
        many = lambda sql: conn.execute(sql, p).fetchall()     # noqa: E731

        # 1. every number on the page (KPIs, hero, badges, money) in one row (FR-10.2, 10.3, 10.7)
        stats = one(f"""
            SELECT
              (SELECT count(*) FROM files f WHERE f.status = 'active' {mine})                                       AS active_files,
              (SELECT count(*) FROM files f WHERE f.status = 'active' AND f.created_at >= date_trunc('month', current_date) {mine}) AS new_month,
              (SELECT count(*) FROM files f WHERE f.status = 'active' AND f.current_stage = 'ready' {mine})          AS ready,
              (SELECT count(*) FROM files f WHERE f.visa_done_on >= date_trunc('month', current_date) {mine})       AS visa_done_month,
              (SELECT count(*) FROM files f WHERE f.status = 'departed' AND f.updated_at >= date_trunc('month', current_date) {mine}) AS departed_month,
              (SELECT count(*) FROM ticket_bookings WHERE created_at >= date_trunc('month', current_date))          AS tickets_month,
              (SELECT count(*) FROM ticket_bookings WHERE travel_date = current_date AND status = 'booked')         AS flights_today,
              (SELECT count(*) FROM files f WHERE f.status = 'active' AND f.passport_location <> 'Office' {mine})   AS passports_out,
              (SELECT count(*) FROM files f WHERE {PASSPORT_STUCK_SQL} {mine})                                       AS passports_stuck,
              (SELECT count(*) FROM messages WHERE status = 'to_send' AND due_at <= now())                         AS to_send,
              (SELECT count(*) FROM enquiries WHERE status = 'new')                                                AS new_enquiries,
              (SELECT count(*) FROM enquiries e WHERE {ENQ_DUE_SQL})                                               AS enq_due,
              (SELECT count(*) FROM files f WHERE f.status = 'active' AND f.updated_at < now() - interval '7 days' {mine}) AS stuck,
              (SELECT coalesce(sum(amount) FILTER (WHERE direction = 'in'), 0) FROM payments WHERE paid_on >= date_trunc('month', current_date)) AS collected,
              (SELECT coalesce(sum(amount) FILTER (WHERE direction = 'out'), 0) FROM payments WHERE paid_on >= date_trunc('month', current_date)) AS paid_out,
              (SELECT coalesce(sum(amount), 0) FROM payments WHERE direction = 'in' AND paid_on = current_date)     AS collected_today,
              d.amount AS due_amount, d.customers AS due_customers
            FROM ({due_totals_sql(f"f.status = 'active' {mine}",
                                  "t.file_id IS NULL AND t.status <> 'cancelled'" + (" AND false" if staff else ""))}) d    -- balances, one pass
        """)

        # 2. the small charts as JSON lists in one row (FR-10.5, 10.7)
        charts = one(f"""
            SELECT
              (SELECT coalesce(json_agg(x ORDER BY x.o), '[]') FROM (
                  SELECT f.current_stage AS stage, count(*) AS n,
                         min(CASE f.current_stage {stage_order} ELSE 99 END) AS o
                  FROM files f WHERE f.status = 'active' {mine} GROUP BY 1 LIMIT 20) x)                          AS pipeline,
              (SELECT coalesce(json_agg(x ORDER BY x.n DESC), '[]') FROM (
                  SELECT f.visa_type, count(*) AS n FROM files f WHERE f.status = 'active' {mine} GROUP BY 1 LIMIT 10) x) AS by_type,
              (SELECT coalesce(json_agg(x ORDER BY x.id), '[]') FROM (
                  SELECT a.id, a.name, coalesce(sum(p.amount), 0) AS n FROM bank_accounts a
                  LEFT JOIN payments p ON p.bank_account_id = a.id AND p.direction = 'in' AND p.paid_on >= date_trunc('month', current_date)
                  WHERE a.is_active GROUP BY a.id, a.name LIMIT 10) x)                                           AS by_account,
              (SELECT coalesce(json_agg(x ORDER BY x.n DESC), '[]') FROM (
                  SELECT u.name, count(f.id) AS n FROM users u LEFT JOIN files f ON f.assigned_to = u.id AND f.status = 'active'
                  WHERE u.is_active AND u.role <> 'accountant' GROUP BY u.id, u.name LIMIT 10) x)               AS team
        """)

        # 3. today's AND tomorrow's agenda in one query: appointments, courier hand-overs, flights (FR-10.4)
        agenda = many(f"""
            SELECT * FROM (
              SELECT a.on_date AS day, a.at_time AS at, s.service AS tag, f.id AS file_id, f.serial_no::text AS ref, c.id AS customer_id,
                     c.name, c.mobile, concat_ws(' · ', CASE WHEN a.attempt_no > 1 THEN 'attempt ' || a.attempt_no END, s.data->>'centre', a.city) AS what,
                     a.attempt_no > 1 AS retest
              FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id
              JOIN customers c ON c.id = f.customer_id
              WHERE a.on_date IN (%(today)s, %(tomorrow)s) AND a.status = 'scheduled' {mine}
              UNION ALL
              SELECT m.sent_on, NULL, 'courier', f.id, f.serial_no::text, c.id, c.name, c.mobile,
                     initcap(m.item) || ' ' || m.from_place || ' → ' || m.to_place, false
              FROM courier_movements m JOIN files f ON f.id = m.file_id JOIN customers c ON c.id = f.customer_id
              WHERE m.sent_on IN (%(today)s, %(tomorrow)s) AND m.received_on IS NULL {mine}
              UNION ALL
              SELECT t.travel_date, (SELECT (l.depart_at AT TIME ZONE 'Asia/Kolkata')::time FROM ticket_legs l WHERE l.booking_id = t.id ORDER BY l.leg_no LIMIT 1),
                     'flight', t.file_id, 'T-' || t.ticket_no, c.id, c.name, c.mobile,
                     coalesce((SELECT (array_agg(l.from_code ORDER BY l.leg_no))[1] || ' → ' || string_agg(l.to_code, ' → ' ORDER BY l.leg_no) FROM ticket_legs l WHERE l.booking_id = t.id), '')
                     || coalesce(' · PNR ' || t.pnr, ''), false
              FROM ticket_bookings t JOIN customers c ON c.id = t.customer_id
              WHERE t.travel_date IN (%(today)s, %(tomorrow)s) AND t.status = 'booked'
            ) x ORDER BY day, at NULLS LAST, name LIMIT 60
        """)

        flights = many(f"""
            SELECT t.id, t.travel_date, t.pnr, t.file_id, c.id AS customer_id, c.name, f.serial_no,
                   (SELECT (array_agg(l.from_code ORDER BY l.leg_no))[1] || ' → ' || string_agg(l.to_code, ' → ' ORDER BY l.leg_no) FROM ticket_legs l WHERE l.booking_id = t.id) AS route,
                   -- a visa-file ticket is paid on the file: show the file's balance
                   CASE WHEN t.file_id IS NULL THEN {BOOKING_BALANCE_SQL} ELSE {FILE_BALANCE_SQL} END AS balance
            FROM ticket_bookings t JOIN customers c ON c.id = t.customer_id LEFT JOIN files f ON f.id = t.file_id
            WHERE t.travel_date BETWEEN current_date AND current_date + 7 AND t.status = 'booked'
            ORDER BY t.travel_date LIMIT 8
        """)
        to_send = many("""
            SELECT m.id, m.body, m.trigger, c.name, c.mobile, mt.title FROM messages m JOIN customers c ON c.id = m.customer_id
            LEFT JOIN message_templates mt ON mt.trigger = m.trigger
            WHERE m.status = 'to_send' AND m.due_at <= now() ORDER BY m.due_at LIMIT 5
        """)
        # FR-10.6 needs attention – each kind capped, newest problems first
        attention = many(f"""
            (SELECT 'failed' AS kind, f.id AS file_id, f.serial_no, c.name, s.service AS detail, NULL::numeric AS amount, NULL::date AS on_date
             FROM file_services s JOIN files f ON f.id = s.file_id JOIN customers c ON c.id = f.customer_id
             WHERE s.status = 'failed' AND f.status = 'active' {mine} ORDER BY s.updated_at DESC LIMIT 3)
            UNION ALL
            (SELECT 'no_result', f.id, f.serial_no, c.name, s.service, NULL, a.on_date
             FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id JOIN customers c ON c.id = f.customer_id
             WHERE a.status = 'scheduled' AND a.on_date < current_date AND f.status = 'active' {mine} ORDER BY a.on_date LIMIT 3)
            UNION ALL
            (SELECT 'ppt_late', f.id, f.serial_no, c.name, NULL, NULL, f.visa_done_on
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE f.status = 'active' AND f.visa_done_on < current_date - 7 AND f.passport_back_on IS NULL {mine} LIMIT 3)
            UNION ALL
            (SELECT 'due_stamping', f.id, f.serial_no, c.name, NULL, {FILE_BALANCE_SQL}, NULL
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE f.status = 'active' AND f.current_stage = 'stamping' AND {FILE_BALANCE_SQL} > 0 {mine} LIMIT 3)
            UNION ALL
            (SELECT 'expiry', f.id, f.serial_no, c.name, NULL, NULL, c.passport_expiry
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE {PASSPORT_EXPIRY_SQL} {mine}
             ORDER BY c.passport_expiry LIMIT 3)
            UNION ALL
            (SELECT 'visa_ending', f.id, f.serial_no, c.name, NULL, NULL, {VISA_LAST_DAY_SQL}
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE {VISA_ENDING_SQL} {mine} ORDER BY 7 LIMIT 3)
            UNION ALL
            (SELECT 'ppt_stuck', f.id, f.serial_no, c.name, f.passport_location, NULL, {PASSPORT_SINCE_SQL}
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE {PASSPORT_STUCK_SQL} {mine} ORDER BY 7 LIMIT 3)
            UNION ALL
            (SELECT 'stuck', f.id, f.serial_no, c.name, f.current_stage, NULL, f.updated_at::date
             FROM files f JOIN customers c ON c.id = f.customer_id
             WHERE f.status = 'active' AND f.updated_at < now() - interval '7 days' {mine} ORDER BY f.updated_at LIMIT 3)
        """)
        passports = many(f"""
            SELECT f.id, f.serial_no, f.passport_location, c.id AS customer_id, c.name, {PASSPORT_SINCE_SQL} AS since,
                   {PASSPORT_STUCK_SQL} AS stuck
            FROM files f JOIN customers c ON c.id = f.customer_id
            WHERE f.status = 'active' AND f.passport_location <> 'Office' {mine} ORDER BY stuck DESC, since NULLS LAST LIMIT 5
        """)
        # flight within a week, money still due (files: their own balance; walk-in tickets: the ticket's)
        flight_due = many(f"""
            SELECT x.*, c.name, c.mobile, pm.id AS msg_id, pm.body AS msg_body FROM (
              SELECT f.id AS file_id, NULL::int AS booking_id, '#' || f.serial_no AS item, f.customer_id, f.assigned_to,
                     fl.flies_on, {FILE_BALANCE_SQL} AS balance
              FROM files f JOIN LATERAL (SELECT min(t.travel_date) AS flies_on FROM ticket_bookings t WHERE t.file_id = f.id
                     AND t.status = 'booked' AND t.travel_date BETWEEN current_date AND current_date + {FLIGHT_DUE_DAYS}) fl ON fl.flies_on IS NOT NULL
              WHERE f.status = 'active' {mine}
              UNION ALL
              SELECT NULL, t.id, 'T-' || t.ticket_no, t.customer_id, NULL, t.travel_date, {BOOKING_BALANCE_SQL}
              FROM ticket_bookings t WHERE t.file_id IS NULL AND t.status = 'booked'
                AND t.travel_date BETWEEN current_date AND current_date + {FLIGHT_DUE_DAYS}
            ) x JOIN customers c ON c.id = x.customer_id
            LEFT JOIN LATERAL (SELECT m.id, m.body FROM messages m WHERE m.trigger = 'balance_due' AND m.status = 'to_send'
                                 AND m.due_at <= now() AND (m.file_id = x.file_id OR (x.file_id IS NULL AND m.booking_id = x.booking_id))
                               ORDER BY m.id DESC LIMIT 1) pm ON true
            WHERE x.balance > 0 ORDER BY x.flies_on, x.balance DESC LIMIT 12
        """)
        # My work today: the files assigned to me that need me (FR-10.4 per person)
        work, work_msgs = [], 0
        if user["role"] != "accountant":
            work = many(f"""
                (SELECT 'appt' AS kind, f.id AS file_id, f.serial_no, c.name, s.service AS detail, a.at_time::text AS note,
                        f.visa_type, f.docs_received
                 FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id
                 JOIN customers c ON c.id = f.customer_id
                 WHERE a.on_date = current_date AND a.status = 'scheduled' AND f.assigned_to = %(uid)s ORDER BY a.at_time NULLS LAST LIMIT 10)
                UNION ALL
                (SELECT 'tomorrow', f.id, f.serial_no, c.name, s.service, a.at_time::text, f.visa_type, f.docs_received
                 FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id
                 JOIN customers c ON c.id = f.customer_id
                 WHERE a.on_date = current_date + 1 AND a.status = 'scheduled' AND f.assigned_to = %(uid)s ORDER BY a.at_time NULLS LAST LIMIT 10)
                UNION ALL
                (SELECT 'result', f.id, f.serial_no, c.name, s.service, to_char(a.on_date, 'DD Mon'), NULL, NULL
                 FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id
                 JOIN customers c ON c.id = f.customer_id
                 WHERE a.on_date < current_date AND a.status = 'scheduled' AND f.status = 'active' AND f.assigned_to = %(uid)s
                 ORDER BY a.on_date LIMIT 10)
                UNION ALL
                (SELECT 'passport', f.id, f.serial_no, c.name, f.passport_location, 'since ' || to_char({PASSPORT_SINCE_SQL}, 'DD Mon'), NULL, NULL
                 FROM files f JOIN customers c ON c.id = f.customer_id
                 WHERE {PASSPORT_STUCK_SQL} AND f.assigned_to = %(uid)s LIMIT 10)
                UNION ALL
                (SELECT 'visa', f.id, f.serial_no, c.name, NULL, 'last day ' || to_char({VISA_LAST_DAY_SQL}, 'DD Mon YYYY'), NULL, NULL
                 FROM files f JOIN customers c ON c.id = f.customer_id
                 WHERE {VISA_ENDING_SQL} AND f.assigned_to = %(uid)s ORDER BY {VISA_LAST_DAY_SQL} LIMIT 10)
                UNION ALL
                (SELECT 'expiry', f.id, f.serial_no, c.name, NULL, 'expires ' || to_char(c.passport_expiry, 'DD Mon YYYY'), NULL, NULL
                 FROM files f JOIN customers c ON c.id = f.customer_id
                 WHERE {PASSPORT_EXPIRY_SQL} AND f.assigned_to = %(uid)s ORDER BY c.passport_expiry LIMIT 10)
                UNION ALL
                (SELECT 'quiet', f.id, f.serial_no, c.name, f.current_stage, 'last ' || to_char(f.updated_at, 'DD Mon'), NULL, NULL
                 FROM files f JOIN customers c ON c.id = f.customer_id
                 WHERE f.status = 'active' AND f.updated_at < now() - interval '7 days' AND f.assigned_to = %(uid)s
                 ORDER BY f.updated_at LIMIT 10)
            """)
            work_msgs = one("""SELECT count(*) AS n FROM messages m JOIN files f ON f.id = m.file_id
                               WHERE m.status = 'to_send' AND m.due_at <= now() AND f.assigned_to = %(uid)s""")["n"]
            lists = doc_lists(conn)            # papers still missing for today's / tomorrow's appointment
            for w in work:
                w["docs_missing"] = docs_missing(lists, w["visa_type"], w["docs_received"]) if w["kind"] in ("appt", "tomorrow") else []
        # enquiries to call now: new ones and follow-ups whose call-back day has come (oldest first)
        enquiries = many(f"""SELECT e.id, e.name, e.mobile, e.service, e.message, e.created_at, e.status, e.note,
                                    {ENQ_CALL_ON_SQL} AS call_on
                             FROM enquiries e WHERE {ENQ_DUE_SQL} ORDER BY {ENQ_CALL_ON_SQL}, e.created_at LIMIT 6""")

    money = None
    if user["role"] in ("owner", "accountant"):          # FR-10.7 – staff never see money totals
        money = {"collected": stats["collected"], "paid_out": stats["paid_out"], "today": stats["collected_today"],
                 "margin": stats["collected"] - stats["paid_out"]}
    agenda_today = [a for a in agenda if a["day"] == today]
    agenda_tomorrow = [a for a in agenda if a["day"] != today]
    stats["appointments_today"] = sum(1 for a in agenda_today if a["tag"] in SERVICES)
    stats["appointments_tomorrow"] = sum(1 for a in agenda_tomorrow if a["tag"] in SERVICES)

    return render(request, "dashboard/index.html", {
        "stats": stats, "due": {"amount": stats["due_amount"], "customers": stats["due_customers"]},
        "agenda_today": agenda_today, "agenda_tomorrow": agenda_tomorrow, "day": "tomorrow" if day == "tomorrow" else "today",
        "pipeline": charts["pipeline"], "by_type": charts["by_type"], "money": money,
        "by_account": charts["by_account"] if money else None, "team": [] if staff else charts["team"],
        "flights": flights, "to_send": to_send, "flight_due": flight_due, "work": work, "work_msgs": work_msgs,
        "my_flight_due": [x for x in flight_due if x["assigned_to"] == user["id"]], "attention": attention, "passports": passports, "enquiries": enquiries,
        "today": today, "SERVICES": SERVICES, "now_hour": datetime.now(IST).hour, "active": "dashboard",
        # the sidebar / tab-bar badges use these instead of their own query
        "nav_counts_ready": {"to_send": stats["to_send"], "enquiries": stats["new_enquiries"]},
    })
