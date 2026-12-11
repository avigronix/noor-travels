"""Visas: check / save a new visa and attach a visa to a file (FR-5.1–5.3).
Used by the Visas page (routes/visas.py) and the registration form (routes/files.py)."""
from fastapi import HTTPException

from common.db import audit, fetch_one, insert
from common.hijri import to_gregorian
from common.messages import queue_message
from common.stages import next_step, refresh_file_stage, sync_contract, to_date


def check_new_visa(v):
    """Errors for a new visa typed in a form: v has visa_no, sponsor_no, profession, visa_date_hijri, visa_date."""
    errors = {}
    if len(v["visa_no"]) < 5: errors["visa_no"] = "Enter the visa number."
    if not v["sponsor_no"]: errors["sponsor_no"] = "Enter the sponsor / company ID."
    if not v["profession"]: errors["profession"] = "Enter the profession on the visa."
    if v["visa_date_hijri"] and not to_gregorian(v["visa_date_hijri"]) and not to_date(v.get("visa_date")):
        errors["visa_date_hijri"] = "Write the Hijri date as DD-MM-YYYY, e.g. 14-05-1448."
    if v["visa_no"] and fetch_one("SELECT 1 FROM visas WHERE visa_no = %s", (v["visa_no"],)):
        errors["visa_no"] = "This visa number is already saved."
    return errors


def save_new_visa(conn, v, photo, user):
    """Insert the visa (and its sponsor the first time – FR-5.2 one sponsor, many visas). Returns the visa row."""
    stype = "Company" if v["sponsor_type"] == "Company" else "Individual"     # contract only for a company
    sp = conn.execute("SELECT * FROM sponsors WHERE sponsor_no = %s LIMIT 1", (v["sponsor_no"],)).fetchone()
    if not sp:
        sp = insert("sponsors", {"sponsor_no": v["sponsor_no"], "name": v["sponsor_name"] or stype, "sponsor_type": stype,
                                 "country": v["country"] or "Saudi Arabia"}, conn=conn)
    elif sp["sponsor_type"] != stype:
        conn.execute("UPDATE sponsors SET sponsor_type = %s, updated_at = now() WHERE id = %s", (stype, sp["id"]))
        audit(user["id"], "update", "sponsor", sp["id"], {"sponsor_type": [sp["sponsor_type"], stype]}, conn=conn)
    visa = insert("visas", {
        "sponsor_id": sp["id"], "country": v["country"] or "Saudi Arabia", "visa_no": v["visa_no"],
        "visa_date_hijri": v["visa_date_hijri"] or None,
        "visa_date": to_date(v.get("visa_date")) or to_gregorian(v["visa_date_hijri"]),
        "profession": v["profession"], "visa_type": "work", "photo_path": photo,
    }, conn=conn)
    audit(user["id"], "create", "visa", visa["id"], {"visa_no": v["visa_no"]}, conn=conn)
    return visa


def visa_taken_by(visa_id, file_id=None):
    """The other active file holding this visa, or None."""
    return fetch_one("SELECT id, serial_no FROM files WHERE visa_id = %s AND status = 'active' AND id <> %s",
                     (visa_id, file_id or 0))


def attach_visa(conn, visa, file_id, reason, user):
    """Attach a visa to an active file (the file's previous visa is released – its history stays, FR-5.3).
    A company sponsor then needs the employment contract stage, an individual one does not."""
    f = conn.execute("SELECT * FROM files WHERE id = %s AND status = 'active'", (file_id,)).fetchone()
    if not f:
        raise HTTPException(400, "File is not active")
    taken = conn.execute("SELECT id, serial_no FROM files WHERE visa_id = %s AND status = 'active' AND id <> %s",
                         (visa["id"], file_id)).fetchone()
    if taken:
        raise HTTPException(409, f"Visa is attached to #{taken['serial_no']} – release it first")
    if f["visa_id"] and f["visa_id"] != visa["id"]:      # the file had another visa – release that one
        conn.execute("UPDATE visa_assignments SET released_on = now(), reason = 'Replaced by another visa'"
                     " WHERE file_id = %s AND visa_id = %s AND released_on IS NULL", (file_id, f["visa_id"]))
    conn.execute("UPDATE files SET visa_id = %s, updated_at = now() WHERE id = %s", (visa["id"], file_id))
    insert("visa_assignments", {"visa_id": visa["id"], "file_id": file_id, "reason": reason, "created_by": user["id"]}, conn=conn)
    audit(user["id"], "visa_attached", "file", file_id, {"visa_no": visa["visa_no"], "reason": reason}, conn=conn)
    contract = sync_contract(conn, file_id, user["id"])      # company sponsor → agreement stage; individual → none
    if contract:
        audit(user["id"], "add_service" if contract == "added" else "remove_service", "file", file_id,
              {"service": "contract", "reason": "Company sponsor – agreement needed" if contract == "added" else "Individual sponsor – no agreement"}, conn=conn)
    refresh_file_stage(conn, file_id)
    return queue_message(conn, "visa_attached", f["customer_id"], file_id=file_id, visa_no=visa["visa_no"],
                         next_step=next_step(conn, file_id))
