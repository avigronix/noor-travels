"""WhatsApp 'To send' queue (SRS 5.11). Free wa.me links only – nothing is sent by the server.

queue_message() fills a template and adds a row to `messages`; staff open it with wa_link() and press Send,
then Mark sent / Skip. Every trigger in the SRS table calls this from the save that causes it.
"""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from common.money import booking_totals, file_totals
from common.web import BUSINESS, inr

IST = ZoneInfo("Asia/Kolkata")
QUIET_FROM, QUIET_TO = 21, 7          # nothing due 9 pm – 7 am except travel-day (FR-11.7)


class _Blank(dict):
    def __missing__(self, key):
        return ""


def now_ist():
    return datetime.now(IST)


def outside_quiet_hours(due, trigger):
    """Move a due time out of 9 pm – 7 am to the next 7 am (travel-day checklists are exempt)."""
    if trigger == "travel_day":
        return due
    local = due.astimezone(IST)
    if local.hour >= QUIET_FROM:
        local = (local + timedelta(days=1)).replace(hour=QUIET_TO, minute=0, second=0, microsecond=0)
    elif local.hour < QUIET_TO:
        local = local.replace(hour=QUIET_TO, minute=0, second=0, microsecond=0)
    return local


def portal_link(conn):
    row = conn.execute("SELECT value FROM settings WHERE key = 'portal_url'").fetchone()
    base = (row and row["value"]) or BUSINESS["site_url"]
    return f"{base}/my" if base else "/my"


def queue_message(conn, trigger, customer_id, file_id=None, booking_id=None, due_at=None,
                  dedupe_key=None, **values):
    """Prepare one message in the To-send list. Returns the new row, or None when the trigger is off,
    the customer has not agreed to WhatsApp updates, or the same dedupe_key was already queued."""
    tpl = conn.execute("SELECT * FROM message_templates WHERE trigger = %s AND is_active", (trigger,)).fetchone()
    cust = conn.execute("SELECT name, mobile, whatsapp_consent FROM customers WHERE id = %s", (customer_id,)).fetchone()
    if not tpl or not cust or not cust["whatsapp_consent"]:
        return None
    body = tpl["body_en"]

    vals = _Blank(name=" ".join(cust["name"].split()), portal_link=portal_link(conn))
    for k, v in values.items():
        vals[k] = inr(v) if k in ("amount", "balance", "total", "received") and not isinstance(v, str) else ("" if v is None else v)
    text = body.format_map(vals).strip()

    due = outside_quiet_hours(due_at or now_ist(), trigger)
    return conn.execute("""
        INSERT INTO messages (customer_id, file_id, booking_id, trigger, body, due_at, dedupe_key)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (dedupe_key) WHERE dedupe_key IS NOT NULL DO NOTHING
        RETURNING *
    """, (customer_id, file_id, booking_id, trigger, text, due, dedupe_key)).fetchone()


def pay_to_text(conn):
    """How to pay, UPI first (most customers pay by UPI): "UPI 98xxxxxxxx or ICICI Bank, Kasia A/c … IFSC …"."""
    upi = conn.execute("SELECT value FROM settings WHERE key = 'upi_id'").fetchone()
    bank = conn.execute("SELECT name, account_no, ifsc FROM bank_accounts WHERE NOT is_cash AND is_active"
                        " ORDER BY id LIMIT 1").fetchone()
    parts = [f"UPI {upi['value'].strip()}"] if upi and (upi["value"] or "").strip() else []
    if bank:
        parts.append(f"{bank['name']} A/c {bank['account_no']} IFSC {bank['ifsc']}")
    return " or ".join(parts) or "our office"


def queue_balance_message(conn, file_id=None, booking_id=None, now=None, by_hand=False):
    """Balance message with total / received / balance as they are right now (FR-11.2), for a file or a walk-in ticket.
    A ticket of a visa file is paid on the file, so it gets the file's message.
    Weekly job: at most one per file per week, plus a new one when the amount changed and the old one was not sent.
    by_hand (staff button): always a fresh one. An unsent message with an old amount is skipped – it would be wrong.
    The amount is the 4th part of the dedupe key: bal:<file>:<week>:<balance>[:<time>] (tbal:<ticket>:… for tickets)."""
    now = now or now_ist()
    if booking_id:
        b = conn.execute("SELECT id, ticket_no, customer_id, file_id FROM ticket_bookings WHERE id = %s", (booking_id,)).fetchone()
        file_id = file_id or b["file_id"]
    if file_id:
        f = conn.execute("SELECT id, serial_no, customer_id FROM files WHERE id = %s", (file_id,)).fetchone()
        t, col, key_id, item, no = file_totals(file_id, conn=conn), "file_id", file_id, f"file {f['serial_no']}", f["serial_no"]
        customer_id, kind = f["customer_id"], "bal"
    else:
        t, col, key_id, item, no = booking_totals(booking_id, conn=conn), "booking_id", booking_id, f"ticket T-{b['ticket_no']}", f"T-{b['ticket_no']}"
        customer_id, kind = b["customer_id"], "tbal"
    amt, prefix = f"{t['balance']:.2f}", f"{kind}:{key_id}:{now.strftime('%G-W%V')}"
    key = f"{prefix}:{amt}" + (f":{int(now.timestamp())}" if by_hand else "")
    conn.execute(f"""
        UPDATE messages SET status = 'skipped', done_at = now()
        WHERE {col} = %s AND trigger = 'balance_due' AND status = 'to_send' AND dedupe_key IS DISTINCT FROM %s
          AND (%s OR split_part(dedupe_key, ':', 4) IS DISTINCT FROM %s)
    """, (key_id, key, by_hand, amt))
    if t["balance"] <= 0:
        return None
    if not by_hand and conn.execute(f"""
        SELECT 1 FROM messages WHERE {col} = %s AND trigger = 'balance_due'
          AND (dedupe_key = %s OR dedupe_key LIKE %s) AND (status = 'sent' OR split_part(dedupe_key, ':', 4) = %s) LIMIT 1
    """, (key_id, prefix, prefix + ":%", amt)).fetchone():
        return None
    pay_to = pay_to_text(conn)
    msg = queue_message(conn, "balance_due", customer_id, file_id=file_id, booking_id=booking_id,
                         due_at=now if by_hand else max(now.replace(hour=10, minute=0, second=0, microsecond=0), now),
                         dedupe_key=key,
                         item=item, file_no=no, total=t["to_collect"], received=t["received"], balance=t["balance"],
                         pay_to=pay_to, bank=pay_to)
    if not msg and by_hand:     # pressed twice in the same second: give back the one just made
        msg = conn.execute("SELECT * FROM messages WHERE dedupe_key = %s AND status = 'to_send'", (key,)).fetchone()
    return msg
