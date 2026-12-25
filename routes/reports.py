"""Reports (SRS 5.13, FR-13.1–13.5). Design: docs/design/Reports.dc.html.

Each report is one SQL in REPORTS below (readable in one place). The page shows it paginated; Excel export is
a streamed CSV (server-side cursor, never all rows in memory); PDF = the print view (browser Print → Save as PDF).
Margin columns and the margin report are owner-only (FR-13.2, CLAUDE rule 10).
"""
import csv
import io
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, StreamingResponse

from common.auth import require_role, require_user
from common.db import audit, fetch_all, fetch_one, paginate, stream, transaction
from common.messages import queue_balance_message
from common.money import BOOKING_BALANCE_SQL, FILE_BALANCE_SQL, due_totals_sql
from common.stages import to_date
from common.web import inr, pager, render, wa_link

router = APIRouter(prefix="/app/reports", tags=["reports"])

_MONTHS = "generate_series(date_trunc('month', %(start)s::date), date_trunc('month', %(end)s::date), interval '1 month')::date"

# key: (title, sql, columns[(key, label, kind)], owner-only column keys, owner-only report)
REPORTS = {
    "summary": ("Monthly summary", f"""
        SELECT m.month,
          (SELECT count(*) FROM files f WHERE date_trunc('month', f.created_at)::date = m.month AND (%(vt)s = '' OR f.visa_type = %(vt)s)) AS opened,
          (SELECT count(*) FROM files f WHERE date_trunc('month', f.visa_done_on)::date = m.month AND (%(vt)s = '' OR f.visa_type = %(vt)s)) AS visa_done,
          (SELECT count(*) FROM audit_log a JOIN files f ON f.id = a.entity_id WHERE a.entity = 'file' AND a.action = 'departed'
              AND date_trunc('month', a.created_at)::date = m.month AND (%(vt)s = '' OR f.visa_type = %(vt)s)) AS departed,
          (SELECT count(*) FROM audit_log a JOIN files f ON f.id = a.entity_id WHERE a.entity = 'file' AND a.action = 'cancel'
              AND date_trunc('month', a.created_at)::date = m.month AND (%(vt)s = '' OR f.visa_type = %(vt)s)) AS cancelled,
          (SELECT coalesce(sum(amount), 0) FROM payments p WHERE p.direction = 'in' AND date_trunc('month', p.paid_on)::date = m.month) AS received,
          (SELECT coalesce(sum(amount), 0) FROM payments p WHERE p.direction = 'out' AND date_trunc('month', p.paid_on)::date = m.month) AS paid_out,
          (SELECT coalesce(sum(amount), 0) FROM payments p WHERE date_trunc('month', p.paid_on)::date = m.month
              AND p.direction = 'in') - (SELECT coalesce(sum(amount), 0) FROM payments p WHERE p.direction = 'out'
              AND date_trunc('month', p.paid_on)::date = m.month) AS margin
        FROM (SELECT {_MONTHS} AS month) m ORDER BY m.month DESC
    """, [("month", "Month", "month"), ("opened", "Opened", "n"), ("visa_done", "Visa done", "n"), ("departed", "Departed", "n"),
          ("cancelled", "Cancelled", "n"), ("received", "Received (₹)", "inr"), ("paid_out", "Paid out (₹)", "inr"),
          ("margin", "Margin (₹) · owner", "inr")], {"margin"}, False),

    "tickets": ("Ticket sales", """
        SELECT date_trunc('month', t.created_at)::date AS month, coalesce(p.name, 'Airline / other') AS supplier,
               count(*) AS tickets, sum(t.selling_price) AS sales, sum(t.cost_price) AS cost, sum(t.selling_price - t.cost_price) AS margin
        FROM ticket_bookings t LEFT JOIN parties p ON p.id = t.supplier_id
        WHERE t.status <> 'cancelled' AND t.created_at::date BETWEEN %(start)s AND %(end)s
        GROUP BY 1, 2 ORDER BY 1 DESC, 2
    """, [("month", "Month", "month"), ("supplier", "Supplier", "text"), ("tickets", "Tickets", "n"), ("sales", "Sales (₹)", "inr"),
          ("cost", "Cost (₹) · owner", "inr"), ("margin", "Margin (₹) · owner", "inr")], {"cost", "margin"}, False),

    # one line per visa file and per walk-in ticket (a file's ticket is paid on the file) – each gets its own balance message
    "balance": ("Balance due", f"""
        SELECT x.*, c.name, c.mobile,
               (SELECT max(m.done_at) FROM messages m WHERE m.trigger = 'balance_due' AND m.status = 'sent'
                  AND (m.file_id = x.file_id OR (x.file_id IS NULL AND m.booking_id = x.booking_id))) AS last_sent,
               pm.id AS msg_id, pm.body AS msg_body
        FROM (SELECT f.id AS file_id, NULL::int AS booking_id, '#' || f.serial_no AS item, f.status, f.customer_id,
                     {FILE_BALANCE_SQL} AS balance
              FROM files f WHERE f.status <> 'cancelled'
              UNION ALL
              SELECT NULL, t.id, 'T-' || t.ticket_no, t.status, t.customer_id, {BOOKING_BALANCE_SQL}
              FROM ticket_bookings t WHERE t.file_id IS NULL AND t.status <> 'cancelled') x
        JOIN customers c ON c.id = x.customer_id
        -- a balance message already waiting in the To-send list: show its Send button straight away
        LEFT JOIN LATERAL (SELECT m.id, m.body FROM messages m WHERE m.trigger = 'balance_due' AND m.status = 'to_send'
                             AND m.due_at <= now() AND (m.file_id = x.file_id OR (x.file_id IS NULL AND m.booking_id = x.booking_id))
                           ORDER BY m.id DESC LIMIT 1) pm ON true
        WHERE x.balance > 0 ORDER BY x.balance DESC, x.item
    """, [("name", "Customer", "customer"), ("mobile", "Mobile", "text"), ("item", "File / ticket", "item"), ("status", "Status", "title"),
          ("balance", "Balance (₹)", "inr"), ("last_sent", "Last balance message", "date"), ("msg_id", "Actions", "balance_msg")], set(), False),

    "payable": ("Payable to centres & agencies", """
        SELECT f.id AS file_id, f.serial_no, c.name, ch.cost, coalesce(pd.paid, 0) AS paid, ch.cost - coalesce(pd.paid, 0) AS payable
        FROM (SELECT file_id, sum(amount) AS cost FROM charges WHERE kind IN ('cost', 'retest') AND file_id IS NOT NULL GROUP BY 1) ch
        JOIN files f ON f.id = ch.file_id JOIN customers c ON c.id = f.customer_id
        LEFT JOIN (SELECT file_id, sum(amount) AS paid FROM payments WHERE direction = 'out' AND kind = 'expense' GROUP BY 1) pd ON pd.file_id = f.id
        WHERE f.status = 'active' AND ch.cost - coalesce(pd.paid, 0) > 0 ORDER BY payable DESC
    """, [("serial_no", "File", "file"), ("name", "Customer", "text"), ("cost", "Costs charged (₹)", "inr"), ("paid", "Paid out (₹)", "inr"),
          ("payable", "Still payable (₹)", "inr")], set(), False),

    "margin": ("File-wise margin", """
        SELECT f.id AS file_id, f.serial_no, c.name, f.visa_type, f.status,
               coalesce((SELECT sum(amount) FROM charges WHERE file_id = f.id), 0) AS charged,
               coalesce((SELECT sum(amount) FROM payments WHERE file_id = f.id AND direction = 'in'), 0) AS received,
               coalesce((SELECT sum(amount) FROM payments WHERE file_id = f.id AND direction = 'out' AND kind = 'expense'), 0) AS expenses,
               coalesce((SELECT sum(amount) FROM charges WHERE file_id = f.id), 0)
                 - coalesce((SELECT sum(amount) FROM payments WHERE file_id = f.id AND direction = 'out' AND kind = 'expense'), 0) AS margin
        FROM files f JOIN customers c ON c.id = f.customer_id
        WHERE f.created_at::date BETWEEN %(start)s AND %(end)s AND (%(vt)s = '' OR f.visa_type = %(vt)s)
        ORDER BY f.serial_no DESC
    """, [("serial_no", "File", "file"), ("name", "Customer", "text"), ("visa_type", "Visa", "title"), ("status", "Status", "title"),
          ("charged", "Charged excl. GST (₹)", "inr"), ("received", "Received (₹)", "inr"), ("expenses", "Expenses (₹)", "inr"),
          ("margin", "Margin (₹)", "inr")], set(), True),

    "gst": ("GST register", """
        SELECT p.paid_on, p.receipt_no, c.name, f.serial_no, p.file_id,
               round(p.amount / (1 + %(gst)s::numeric / 100), 2) AS taxable,
               round((p.amount - p.amount / (1 + %(gst)s::numeric / 100)) / 2, 2) AS cgst,
               p.amount - round(p.amount / (1 + %(gst)s::numeric / 100), 2) - round((p.amount - p.amount / (1 + %(gst)s::numeric / 100)) / 2, 2) AS sgst,
               p.amount AS total, p.mode
        FROM payments p LEFT JOIN customers c ON c.id = p.customer_id LEFT JOIN files f ON f.id = p.file_id
        WHERE p.direction = 'in' AND (p.for_service_charge OR p.kind = 'reversal') AND p.paid_on BETWEEN %(start)s AND %(end)s
        ORDER BY p.paid_on, p.id
    """, [("paid_on", "Date", "date"), ("receipt_no", "Receipt", "text"), ("name", "Customer", "text"), ("serial_no", "File", "file"),
          ("taxable", "Taxable (₹)", "money"), ("cgst", "CGST (₹)", "money"), ("sgst", "SGST (₹)", "money"), ("total", "Total (₹)", "money"),
          ("mode", "Mode", "upper")], set(), False),

    "closed": ("Departed & cancelled", """
        SELECT a.created_at::date AS on_date, a.action, f.id AS file_id, f.serial_no, c.name, f.visa_type, f.cancel_reason
        FROM audit_log a JOIN files f ON f.id = a.entity_id JOIN customers c ON c.id = f.customer_id
        WHERE a.entity = 'file' AND a.action IN ('departed', 'cancel') AND a.created_at::date BETWEEN %(start)s AND %(end)s
          AND (%(vt)s = '' OR f.visa_type = %(vt)s)
        ORDER BY a.created_at DESC
    """, [("on_date", "Date", "date"), ("action", "What", "title"), ("serial_no", "File", "file"), ("name", "Customer", "text"),
          ("visa_type", "Visa", "title"), ("cancel_reason", "Reason", "text")], set(), False),

    "retests": ("Retest log", """
        SELECT a.on_date, s.service, a.attempt_no, a.result, f.id AS file_id, f.serial_no, c.name,
               (SELECT ch.amount FROM charges ch WHERE ch.file_service_id = s.id AND ch.kind = 'retest' ORDER BY ch.id LIMIT 1) AS charge
        FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id JOIN customers c ON c.id = f.customer_id
        WHERE a.status = 'failed' AND a.on_date BETWEEN %(start)s AND %(end)s ORDER BY a.on_date DESC
    """, [("on_date", "Date", "date"), ("service", "Stage", "stage"), ("attempt_no", "Attempt", "n"), ("result", "Result", "text"),
          ("serial_no", "File", "file"), ("name", "Customer", "text"), ("charge", "Retest charge (₹)", "inr")], set(), False),

    "passports": ("Passports outside the office", """
        SELECT f.id AS file_id, f.serial_no, c.name, c.mobile, f.passport_location,
               (SELECT max(coalesce(m.received_on, m.sent_on)) FROM courier_movements m WHERE m.file_id = f.id AND m.item = 'passport') AS since
        FROM files f JOIN customers c ON c.id = f.customer_id
        WHERE f.status = 'active' AND f.passport_location <> 'Office' ORDER BY since NULLS LAST
    """, [("serial_no", "File", "file"), ("name", "Customer", "text"), ("mobile", "Mobile", "text"), ("passport_location", "Where", "text"),
          ("since", "Since", "date")], set(), False),

    # owner only: what each person did in the period (who opened, collected, sent, finished stages)
    "staff": ("Staff work", """
        SELECT u.name, u.role,
          (SELECT count(*) FROM files f WHERE f.created_by = u.id AND f.created_at::date BETWEEN %(start)s AND %(end)s)       AS files_opened,
          (SELECT count(*) FROM files f WHERE f.assigned_to = u.id AND f.status = 'active')                                   AS active_files,
          (SELECT count(*) FROM ticket_bookings t WHERE t.created_by = u.id AND t.created_at::date BETWEEN %(start)s AND %(end)s) AS tickets,
          (SELECT count(*) FROM audit_log a WHERE a.user_id = u.id AND a.action = 'stage_done'
             AND a.created_at::date BETWEEN %(start)s AND %(end)s)                                                            AS stages_done,
          (SELECT coalesce(sum(p.amount), 0) FROM payments p WHERE p.created_by = u.id AND p.direction = 'in'
             AND p.paid_on BETWEEN %(start)s AND %(end)s)                                                                     AS collected,
          (SELECT coalesce(sum(p.amount), 0) FROM payments p WHERE p.created_by = u.id AND p.direction = 'in' AND p.mode = 'cash'
             AND p.paid_on BETWEEN %(start)s AND %(end)s)                                                                     AS cash,
          (SELECT count(*) FROM messages m WHERE m.done_by = u.id AND m.status = 'sent'
             AND m.done_at::date BETWEEN %(start)s AND %(end)s)                                                               AS messages_sent
        FROM users u WHERE u.is_active ORDER BY collected DESC, files_opened DESC, u.name
    """, [("name", "Staff", "text"), ("role", "Role", "title"), ("files_opened", "Files opened", "n"), ("active_files", "Active files now", "n"),
          ("tickets", "Tickets", "n"), ("stages_done", "Stages done", "n"), ("collected", "Collected (₹)", "inr"), ("cash", "of it cash (₹)", "inr"),
          ("messages_sent", "WhatsApp sent", "n")], set(), True),

    "messages": ("Messages sent", f"""
        SELECT m.month,
          (SELECT count(*) FROM messages x WHERE date_trunc('month', x.created_at)::date = m.month) AS prepared,
          (SELECT count(*) FROM messages x WHERE x.status = 'sent' AND date_trunc('month', x.created_at)::date = m.month) AS sent,
          (SELECT count(*) FROM messages x WHERE x.status = 'skipped' AND date_trunc('month', x.created_at)::date = m.month) AS skipped,
          (SELECT round(100.0 * count(*) FILTER (WHERE x.status = 'sent') / nullif(count(*) FILTER (WHERE x.status <> 'to_send'), 0))
             FROM messages x WHERE date_trunc('month', x.created_at)::date = m.month) AS rate
        FROM (SELECT {_MONTHS} AS month) m ORDER BY m.month DESC
    """, [("month", "Month", "month"), ("prepared", "Prepared", "n"), ("sent", "Sent", "n"), ("skipped", "Skipped", "n"),
          ("rate", "Sent rate %", "n")], set(), False),
}


def _period(period, start, end):
    today = date.today()
    if period == "month":
        return today.replace(day=1), today
    if period == "fy":
        y = today.year if today.month >= 4 else today.year - 1
        return date(y, 4, 1), today
    if period == "custom" and to_date(start) and to_date(end):
        return to_date(start), to_date(end)
    m, y = today.month - 5, today.year                 # default: last 6 months
    if m <= 0:
        m, y = m + 12, y - 1
    return date(y, m, 1), today


def _spec(name, user):
    spec = REPORTS.get(name)
    if not spec or (spec[4] and user["role"] != "owner"):
        raise HTTPException(404)
    title, sql, cols, owner_cols, _ = spec
    if user["role"] != "owner":
        cols = [c for c in cols if c[0] not in owner_cols]
    return title, sql, cols


def _params(period, start, end, visa_type):
    from common.stages import setting
    d1, d2 = _period(period, start, end)
    return d1, d2, {"start": d1, "end": d2, "vt": visa_type if visa_type in ("work", "umrah", "family", "tourist") else "",
                    "gst": float(setting("gst_rate", "18") or 0)}


@router.get("")
def reports_home(user=Depends(require_user)):
    return RedirectResponse("/app/reports/summary", status_code=303)


# ---------------------------------------------------------------- balance list: message per line
@router.post("/balance/message")
def balance_message(request: Request, file_id: int | None = None, booking_id: int | None = None, card: int = 0,
                    user=Depends(require_role("owner", "staff"))):
    """'Balance message' on a line of the Balance due list: a fresh message, then Send / Mark sent in its place."""
    if not file_id and not booking_id:
        raise HTTPException(404)
    with transaction() as conn:
        msg = queue_balance_message(conn, file_id=file_id, booking_id=booking_id, by_hand=True)
        if msg:
            audit(user["id"], "balance_message", "file" if file_id else "ticket", file_id or booking_id,
                  {"message_id": msg["id"], "from": "balance list"}, conn=conn)
    mobile = fetch_one("SELECT mobile FROM customers WHERE id = %s", (msg["customer_id"],))["mobile"] if msg else None
    return render(request, "reports/_balance_msg.html", {"r": {"file_id": file_id, "booking_id": booking_id, "msg_id": msg and msg["id"],
                                                               "msg_body": msg and msg["body"], "mobile": mobile},
                                                         "failed": not msg, "card": card})


# ---------------------------------------------------------------- day book: one day's money by account
# Cash is "how it came" (mode), the rest by the account it went into – so a cash entry without an account still counts as cash.
_ACCOUNT = "CASE WHEN p.mode = 'cash' THEN 'Cash' ELSE coalesce(a.name, 'Bank – account not chosen') END"
_DAY_ROWS = f"""
    SELECT p.id, p.direction, p.kind, p.amount, p.mode, p.ref_no, p.receipt_no, p.note, p.paid_by, p.created_at,
           {_ACCOUNT} AS account, u.name AS staff, c.name AS customer, c.id AS customer_id, pa.name AS party,
           f.id AS file_id, f.serial_no, t.id AS booking_id, t.ticket_no
    FROM payments p LEFT JOIN bank_accounts a ON a.id = p.bank_account_id LEFT JOIN users u ON u.id = p.created_by
    LEFT JOIN files f ON f.id = p.file_id LEFT JOIN ticket_bookings t ON t.id = p.booking_id
    LEFT JOIN customers c ON c.id = coalesce(p.customer_id, f.customer_id, t.customer_id)
    LEFT JOIN parties pa ON pa.id = p.party_id
    WHERE p.paid_on = %(day)s ORDER BY p.created_at, p.id
"""


def _day_summary(d, accounts, cash_by_staff, total):
    """The day in a few lines for the owner's WhatsApp (free wa.me link, FR-11.1)."""
    n = fetch_one("""SELECT (SELECT count(*) FROM files WHERE created_at::date = %(d)s) AS files,
                            (SELECT count(*) FROM ticket_bookings WHERE created_at::date = %(d)s) AS tickets,
                            (SELECT count(*) FROM audit_log WHERE entity = 'file' AND action IN ('departed', 'auto_departed')
                               AND created_at::date = %(d)s) AS departed""", {"d": d})
    due = fetch_one(due_totals_sql("f.status = 'active'", "t.file_id IS NULL AND t.status <> 'cancelled'"))
    split = ", ".join(f"{a['account'].split(',')[0]} {inr(a['money_in'])}" for a in accounts if a["money_in"])
    lines = [f"*Noor Travels – {d.strftime('%d %b %Y')}*", "",
             f"Received: {inr(total['in'])}" + (f" ({split})" if split else ""),
             f"Paid out: {inr(total['out'])}",
             f"Net: {inr(total['in'] - total['out'])}"]
    if cash_by_staff:
        lines.append("Cash with: " + ", ".join(f"{s['staff']} {inr(s['cash_in'] - s['cash_out'])}" for s in cash_by_staff))
    lines += ["", f"New files: {n['files']} · Tickets: {n['tickets']} · Departed: {n['departed']}",
              f"Balance due now: {inr(due['amount'])} ({due['customers']} customers)"]
    return "\n".join(lines)


def _day(day):
    from common.stages import to_date
    return to_date(day) or date.today()


@router.get("/daybook")
def daybook(request: Request, day: str = "", pg: dict = Depends(pager), user=Depends(require_user)):
    d = _day(day)
    accounts = fetch_all(f"""
        SELECT {_ACCOUNT} AS account, bool_or(p.mode = 'cash') AS is_cash,
               coalesce(sum(p.amount) FILTER (WHERE p.direction = 'in'), 0) AS money_in,
               coalesce(sum(p.amount) FILTER (WHERE p.direction = 'out'), 0) AS money_out, count(*) AS n
        FROM payments p LEFT JOIN bank_accounts a ON a.id = p.bank_account_id
        WHERE p.paid_on = %s GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 20
    """, (d,))
    cash_by_staff = fetch_all("""
        SELECT coalesce(u.name, '—') AS staff,
               coalesce(sum(p.amount) FILTER (WHERE p.direction = 'in'), 0) AS cash_in,
               coalesce(sum(p.amount) FILTER (WHERE p.direction = 'out'), 0) AS cash_out
        FROM payments p LEFT JOIN users u ON u.id = p.created_by
        WHERE p.paid_on = %s AND p.mode = 'cash' GROUP BY 1 ORDER BY 1 LIMIT 20
    """, (d,))
    total = {"in": sum(a["money_in"] for a in accounts), "out": sum(a["money_out"] for a in accounts)}
    owner = fetch_one("SELECT mobile FROM users WHERE role = 'owner' AND is_active AND coalesce(mobile, '') <> '' ORDER BY id LIMIT 1")
    return render(request, "reports/daybook.html", {
        "summary_link": wa_link(owner["mobile"] if owner else "", _day_summary(d, accounts, cash_by_staff, total)),
        "d": d, "prev": d - timedelta(days=1), "next": d + timedelta(days=1) if d < date.today() else None,
        "accounts": accounts, "cash_by_staff": cash_by_staff, "total": total,
        "result": paginate(_DAY_ROWS, {"day": d}, **pg), "tabs": _tabs(user), "name": "daybook", "active": "reports",
    }, partial="reports/_daybook.html")


@router.get("/daybook.csv")
def daybook_csv(day: str = "", user=Depends(require_user)):
    d = _day(day)

    def gen():
        buf = io.StringIO()
        w = csv.writer(buf)
        buf.write("\ufeff")
        w.writerow(["Time", "In / out", "Customer / paid to", "File / ticket", "Account", "Mode", "Ref no.", "Receipt",
                    "Amount", "Paid by", "Staff", "Note"])
        for i, r in enumerate(stream(_DAY_ROWS, {"day": d})):
            w.writerow([r["created_at"].strftime("%H:%M"), r["direction"], r["party"] or r["customer"] or "",
                        f"#{r['serial_no']}" if r["serial_no"] else (f"T-{r['ticket_no']}" if r["ticket_no"] else ""),
                        r["account"], r["mode"], r["ref_no"] or "", r["receipt_no"] or "", r["amount"], r["paid_by"] or "",
                        r["staff"] or "", r["note"] or ""])
            if i % 500 == 0:
                yield buf.getvalue(); buf.seek(0); buf.truncate()
        yield buf.getvalue()
    return StreamingResponse(gen(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="daybook-{d}.csv"'})


def _tabs(user):
    tabs = [(k, v[0]) for k, v in REPORTS.items() if not v[4] or user["role"] == "owner"]
    return tabs[:2] + [("daybook", "Day book")] + tabs[2:]


@router.get("/{name}")
def report(request: Request, name: str, period: str = "6m", start: str = "", end: str = "", visa_type: str = "",
           print: str = "", pg: dict = Depends(pager), user=Depends(require_user)):
    if name.endswith(".csv"):
        return export(name[:-4], period, start, end, visa_type, user)
    title, sql, cols = _spec(name, user)
    d1, d2, params = _params(period, start, end, visa_type)
    if print:
        pg = {"page": 1, "per_page": 100}
    result = paginate(sql, params, **pg)
    chart = None
    if name == "summary":
        rows = list(reversed(result["rows"]))
        top = max([max(r["opened"], r["departed"]) for r in rows] + [1])
        chart = {"rows": rows, "top": top}
    tabs = _tabs(user)
    return render(request, "reports/page.html", {
        "name": name, "title": title, "cols": cols, "result": result, "tabs": tabs, "period": period, "start": start,
        "end": end, "visa_type": visa_type, "d1": d1, "d2": d2, "chart": chart, "print_view": bool(print),
        "active": "reports", "qs": request.url.query,
    }, partial="reports/_table.html")


def export(name, period, start, end, visa_type, user):
    """FR-13.5: CSV opens in Excel. Streamed in chunks through a server-side cursor."""
    title, sql, cols = _spec(name, user)
    cols = [c for c in cols if c[2] != "balance_msg"]
    _d1, _d2, params = _params(period, start, end, visa_type)

    def gen():
        buf = io.StringIO()
        w = csv.writer(buf)
        buf.write("﻿")                              # BOM so Excel reads ₹ / Hindi names correctly
        w.writerow([c[1] for c in cols])
        for i, r in enumerate(stream(sql, params)):
            w.writerow(["" if r[c[0]] is None else r[c[0]] for c in cols])
            if i % 500 == 0:
                yield buf.getvalue(); buf.seek(0); buf.truncate()
        yield buf.getvalue()
    return StreamingResponse(gen(), media_type="text/csv; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}-{date.today()}.csv"'})
