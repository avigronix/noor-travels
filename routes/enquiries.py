"""Website enquiries (SRS 5.15): call, WhatsApp, follow-up with a call-back date, or convert to a registration /
ticket (FR-16.2)."""
import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, Form, HTTPException, Request

from common.auth import require_role, require_user
from common.db import audit, fetch_one, paginate
from common.stages import to_date
from common.web import pager, render

router = APIRouter(prefix="/app/enquiries", tags=["enquiries"])
STATUSES = [("new", "New"), ("follow_up", "Follow-up"), ("converted", "Converted"), ("closed", "Closed")]
FOLLOW_UP_DAYS = 2         # "Follow-up" without a date → call again after 2 days
# When to call (alias e): the date set on the card; a new enquiry the same day; a follow-up 2 days after the last change.
ENQ_CALL_ON_SQL = f"""coalesce(e.follow_up_on, CASE WHEN e.status = 'new' THEN e.created_at::date
                                                     ELSE e.updated_at::date + {FOLLOW_UP_DAYS} END)"""
ENQ_DUE_SQL = f"(e.status IN ('new', 'follow_up') AND {ENQ_CALL_ON_SQL} <= current_date)"


@router.get("")
def enquiry_list(request: Request, status: str = "open", q: str = "", pg: dict = Depends(pager), user=Depends(require_user)):
    where, params = ["true"], {}
    if status == "open":
        where.append("e.status IN ('new', 'follow_up')")
    elif status == "due":                          # call back today (or overdue)
        where.append(ENQ_DUE_SQL)
    elif status in dict(STATUSES):
        where.append("e.status = %(st)s"); params["st"] = status
    if q.strip():
        where.append("(e.name ILIKE %(q)s OR e.mobile ILIKE %(q)s)"); params["q"] = f"%{q.strip()}%"
    result = paginate(f"""
        SELECT e.*, c.name AS customer_name, {ENQ_CALL_ON_SQL} AS call_on, {ENQ_DUE_SQL} AS due
        FROM enquiries e LEFT JOIN customers c ON c.id = e.customer_id
        WHERE {' AND '.join(where)}
        ORDER BY (e.status IN ('new', 'follow_up')) DESC, {ENQ_DUE_SQL} DESC, {ENQ_CALL_ON_SQL}, e.created_at DESC
    """, params, **pg)
    counts = fetch_one(f"""SELECT count(*) FILTER (WHERE status = 'new') AS new, count(*) FILTER (WHERE status = 'follow_up') AS follow_up,
                                  count(*) FILTER (WHERE {ENQ_DUE_SQL}) AS due
                           FROM enquiries e WHERE status IN ('new', 'follow_up')""")
    return render(request, "enquiries/list.html", {"result": result, "status": status, "q": q, "statuses": STATUSES,
                                                    "counts": counts, "today": date.today(), "active": "enquiries"},
                  partial="enquiries/_rows.html")


@router.post("/{eid}/status")
def set_status(eid: int, request: Request, status: str = Form(...), note: str = Form("", max_length=300),
               call_on: str = Form("", max_length=10), user=Depends(require_role("owner", "staff"))):
    if status not in dict(STATUSES):
        raise HTTPException(400)
    when = None
    if status == "follow_up":                      # call-back date: typed, else after 2 days; never in the past
        when = max(to_date(call_on) or date.today() + timedelta(days=FOLLOW_UP_DAYS), date.today())
    e = fetch_one(f"""UPDATE enquiries e SET status = %s, note = coalesce(nullif(%s, ''), note), follow_up_on = %s, updated_at = now()
                      WHERE id = %s RETURNING e.*, {ENQ_CALL_ON_SQL} AS call_on, {ENQ_DUE_SQL} AS due""",
                  (status, note.strip(), when, eid))
    if not e:
        raise HTTPException(404)
    audit(user["id"], "update", "enquiry", eid, {"status": status, "call_on": str(when or ""), "note": note.strip()[:300]})
    resp = render(request, "enquiries/_card.html", {"e": {**e, "customer_name": None}, "statuses": STATUSES, "today": date.today()})
    resp.headers["HX-Trigger"] = json.dumps({"toast": f"Call back on {when:%d %b}" if when else dict(STATUSES)[status]})
    return resp
