"""PIN code → district and state for the customer forms (the form fills both fields when a PIN is typed).

Looked up once from India Post's free public PIN directory (api.postalpincode.in – no key, no cost) and kept
in the `pincodes` table, so every later lookup of that PIN is instant and works without the internet.
"""
import json
import re
from collections import Counter
from urllib.request import Request as HttpRequest, urlopen

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from common.auth import require_user
from common.db import execute, fetch_one

router = APIRouter(prefix="/app/pincode", tags=["pincode"])
INDIA_POST = "https://api.postalpincode.in/pincode/{}"


def _from_india_post(pin):
    """(district, state) or None. A PIN can span two districts – the one with most post offices wins."""
    req = HttpRequest(INDIA_POST.format(pin), headers={"User-Agent": "Mozilla/5.0 (pincode lookup)"})
    with urlopen(req, timeout=5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    offices = (data[0].get("PostOffice") or []) if data and data[0].get("Status") == "Success" else []
    if not offices:
        return None
    (district, state), _n = Counter((o["District"], o["State"]) for o in offices).most_common(1)[0]
    return district, state


@router.get("")
def lookup(pin: str = "", user=Depends(require_user)):
    pin = re.sub(r"\D", "", pin)
    if not re.fullmatch(r"[1-9]\d{5}", pin):
        return JSONResponse({"found": False})
    row = fetch_one("SELECT district, state FROM pincodes WHERE pin = %s", (pin,))
    if not row:
        try:
            found = _from_india_post(pin)
        except Exception:                       # no internet / service down – the user types it in
            found = None
        if not found:
            return JSONResponse({"found": False})
        execute("INSERT INTO pincodes (pin, district, state) VALUES (%s, %s, %s) ON CONFLICT (pin) DO NOTHING",
                (pin, found[0], found[1]))
        row = {"district": found[0], "state": found[1]}
    return JSONResponse({"found": True, "district": row["district"], "state": row["state"]},
                        headers={"Cache-Control": "private, max-age=86400"})
