"""Background jobs – the web app runs them every 30 minutes by itself (loop() below, started in main.py).
By hand, one round:   python jobs.py

Adds due reminders to the WhatsApp 'To send' list (SRS 5.11). Safe to run any number of times: every
reminder has a dedupe_key, so it is inserted once. Quiet hours 9 pm – 7 am are applied by queue_message
(travel-day checklists are exempt); cancelled and departed files get nothing (FR-11.7).
"""
import asyncio
import os
import time
from datetime import datetime, timedelta

import psycopg
from dotenv import load_dotenv

load_dotenv()

from common.db import pool, transaction  # noqa: E402
from common.messages import IST, queue_balance_message, queue_message  # noqa: E402
from common.money import BOOKING_BALANCE_SQL, FILE_BALANCE_SQL  # noqa: E402
from common.stages import DOCUMENTS, SERVICES, auto_update_file  # noqa: E402


def appointment_reminders(conn, now):
    """Evening before at 6 pm, and the morning of at 7 am (SRS trigger table)."""
    today, n = now.date(), 0
    rows = conn.execute("""
        SELECT a.id, a.on_date, a.at_time, a.city, s.service, s.data->>'centre' AS centre, f.id AS file_id, f.customer_id
        FROM stage_attempts a JOIN file_services s ON s.id = a.file_service_id JOIN files f ON f.id = s.file_id
        WHERE a.status = 'scheduled' AND a.on_date BETWEEN %s AND %s AND f.status = 'active'
        LIMIT 1000
    """, (today, today + timedelta(days=1))).fetchall()
    for r in rows:
        values = dict(stage=SERVICES[r["service"]]["label"], date=r["on_date"].strftime("%d %b"),
                      time=r["at_time"].strftime("%I:%M %p").lstrip("0") if r["at_time"] else "centre hours",
                      place=", ".join(x for x in (r["centre"], r["city"]) if x), documents=DOCUMENTS.get(r["service"], ""))
        day_before = datetime.combine(r["on_date"] - timedelta(days=1), datetime.min.time(), tzinfo=IST).replace(hour=18)
        morning = datetime.combine(r["on_date"], datetime.min.time(), tzinfo=IST).replace(hour=7)
        if now < datetime.combine(r["on_date"], datetime.min.time(), tzinfo=IST):
            n += bool(queue_message(conn, "appointment_reminder", r["customer_id"], file_id=r["file_id"],
                                    due_at=day_before, dedupe_key=f"appt:{r['id']}:eve", **values))
        n += bool(queue_message(conn, "appointment_reminder", r["customer_id"], file_id=r["file_id"],
                                due_at=morning, dedupe_key=f"appt:{r['id']}:morn", **values))
    # an appointment that moved or was cancelled: its old reminders are skipped, not deleted
    conn.execute("""
        UPDATE messages m SET status = 'skipped', done_at = now()
        FROM stage_attempts a WHERE m.status = 'to_send' AND m.dedupe_key IN ('appt:' || a.id || ':eve', 'appt:' || a.id || ':morn')
          AND a.status <> 'scheduled'
    """)
    return n


def balance_reminders(conn, now):
    """Every 7 days while a balance is due on an active file (one per file per ISO week, new one if the amount changed)."""
    # paid up meanwhile → an unsent reminder would ask for money that is not due
    conn.execute(f"""
        UPDATE messages m SET status = 'skipped', done_at = now() FROM files f
        WHERE m.file_id = f.id AND m.trigger = 'balance_due' AND m.status = 'to_send' AND {FILE_BALANCE_SQL} <= 0
    """)
    conn.execute(f"""
        UPDATE messages m SET status = 'skipped', done_at = now() FROM ticket_bookings t
        WHERE m.booking_id = t.id AND m.file_id IS NULL AND m.trigger = 'balance_due' AND m.status = 'to_send'
          AND {BOOKING_BALANCE_SQL} <= 0
    """)
    rows = conn.execute(f"""
        SELECT f.id FROM files f WHERE f.status = 'active' AND {FILE_BALANCE_SQL} > 0 ORDER BY f.id LIMIT 2000
    """).fetchall()
    return sum(bool(queue_balance_message(conn, r["id"], now=now)) for r in rows)


def travel_reminders(conn, now):
    """Travel-day checklist at 6 am on the day of the flight (exempt from quiet hours)."""
    today, n = now.date(), 0
    rows = conn.execute("""
        SELECT t.id, t.customer_id, t.file_id, t.pnr, t.travel_date,
               (SELECT (array_agg(l.from_code ORDER BY l.leg_no))[1] || ' → ' || string_agg(l.to_code, ' → ' ORDER BY l.leg_no) FROM ticket_legs l WHERE l.booking_id = t.id) AS route
        FROM ticket_bookings t LEFT JOIN files f ON f.id = t.file_id
        WHERE t.status = 'booked' AND t.travel_date BETWEEN %s AND %s AND (f.id IS NULL OR f.status <> 'cancelled')
        LIMIT 1000
    """, (today, today + timedelta(days=1))).fetchall()
    for r in rows:
        at = datetime.combine(r["travel_date"], datetime.min.time(), tzinfo=IST).replace(hour=6)
        n += bool(queue_message(conn, "travel_day", r["customer_id"], file_id=r["file_id"], booking_id=r["id"], due_at=at,
                                dedupe_key=f"travel:{r['id']}", route=r["route"] or "", pnr=r["pnr"] or "",
                                date=r["travel_date"].strftime("%d %b %Y")))
    return n


def birthday_messages(conn, now):
    """Birthday wish at 9 am on the day (once a year per customer). 29 Feb birthdays get it on 28 Feb in other years."""
    today = now.date()
    days = [today.strftime("%m-%d")]
    if days[0] == "02-28" and not (today.year % 4 == 0 and (today.year % 100 != 0 or today.year % 400 == 0)):
        days.append("02-29")
    rows = conn.execute("""SELECT id FROM customers WHERE whatsapp_consent AND dob IS NOT NULL AND to_char(dob, 'MM-DD') = ANY(%s)
                           ORDER BY id LIMIT 500""", (days,)).fetchall()
    at = datetime.combine(today, datetime.min.time(), tzinfo=IST).replace(hour=9)
    # a wish is only worth sending on the day (festival: within 3 days) – old unsent ones leave the list
    conn.execute("""UPDATE messages SET status = 'skipped', done_at = now() WHERE status = 'to_send'
                    AND ((trigger = 'birthday' AND due_at < %s) OR (trigger = 'festival' AND due_at < %s))""",
                 (datetime.combine(today, datetime.min.time(), tzinfo=IST),
                  datetime.combine(today - timedelta(days=3), datetime.min.time(), tzinfo=IST)))
    return sum(bool(queue_message(conn, "birthday", r["id"], due_at=at, dedupe_key=f"bday:{r['id']}:{today.year}"))
               for r in rows)


def auto_files(conn):
    """Passport place and Departed follow the VFS / visa-done / flight dates (common/stages.py auto_update_file),
    so lists and the dashboard are right even for files nobody opened today."""
    ids = [r["id"] for r in conn.execute("SELECT id FROM files WHERE status = 'active' ORDER BY id LIMIT 5000").fetchall()]
    for file_id in ids:
        auto_update_file(conn, file_id)
    return conn.execute("SELECT count(*) AS n FROM files WHERE id = ANY(%s) AND status = 'departed'", (ids,)).fetchone()["n"]


def run_once():
    """One round of every job (the pool must be open). Returns what it did."""
    now = datetime.now(IST)
    with transaction() as conn:
        departed = auto_files(conn)
    with transaction() as conn:
        counts = {"auto_departed": departed, "appointments": appointment_reminders(conn, now),
                  "balance": balance_reminders(conn, now), "travel": travel_reminders(conn, now),
                  "birthdays": birthday_messages(conn, now)}
    print(f"{now:%Y-%m-%d %H:%M} jobs: {counts}", flush=True)
    return counts


# ---------------------------------------------------------------- inside the web app (main.py lifespan)
# The app runs these jobs itself every 30 minutes, so one pm2 service does everything (no cron needed).
# With WORKERS=2 there are two app processes: the one that holds a Postgres advisory lock is the "leader" and
# is the only one that runs the jobs. It keeps the lock on its own connection while it lives; when it stops,
# the lock is freed and another worker takes over at the next half hour. Jobs run in a thread – the site
# never waits for them.

LEADER_LOCK = 4203101          # any fixed number – the same in every worker
SLOT = 30 * 60                 # every 30 minutes, at :00 and :30


def _take_lead():
    """A connection holding the leader lock, or None when another worker already leads."""
    conn = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
    if conn.execute("SELECT pg_try_advisory_lock(%s)", (LEADER_LOCK,)).fetchone()[0]:
        return conn
    conn.close()
    return None


async def loop(first_wait=60):
    lead, wait = None, first_wait      # first round a minute after start (a deploy refreshes everything at once)
    try:
        while True:
            await asyncio.sleep(wait)
            wait = SLOT - time.time() % SLOT + 5
            try:
                if lead is not None:
                    await asyncio.to_thread(lead.execute, "SELECT 1")      # still connected = still the leader
                else:
                    lead = await asyncio.to_thread(_take_lead)
                if lead is not None:
                    await asyncio.to_thread(run_once)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 – a failed round must never stop the loop or the app
                print(f"jobs: round failed: {e!r}", flush=True)
                if lead is not None and lead.broken:
                    lead = None
    finally:                           # app stopping: give the lock back at once
        if lead is not None and not lead.closed:
            lead.close()


def main():
    """Run one round by hand:  python jobs.py"""
    pool.open(wait=True)
    try:
        run_once()
    finally:
        pool.close()


if __name__ == "__main__":
    main()
