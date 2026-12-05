"""Source-gated cash-only research decision. Never a broker instruction.

BUY is a *research entry setup*; SELL is available only when confirmed paper
shares are already held. Without a holding a bearish signal means AVOID.
"""
from datetime import date, datetime
from zoneinfo import ZoneInfo
import math
import numpy as np

PROVIDERS={"angelone","upstox","yahoo","yahoo_batch","yahoo_v8"}
SETUPS={"BREAKOUT","RS-LEADER","PULLBACK","BOUNCE"}


def _true_flag(value):
    """Strict boolean adapter: CSV strings such as 'false' are not truthy."""
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes"}
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    return isinstance(value, (int, float, np.integer, np.floating)) and math.isfinite(value) and value == 1


def _number(value):
    if isinstance(value, (bool, np.bool_)):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def dated_research_signal(row, *, session, today, min_event_buffer_days=14):
    """Surface technical setups independently of the portfolio action."""
    side = row.get("research_action_verdict")
    price = _number(row.get("price"))
    source = str(row.get("source") or "").strip().lower()
    if (side not in ("BUY", "SELL") or source not in PROVIDERS or price is None or price <= 0
            or str(row.get("asof") or "")[:10] != session.isoformat()):
        return None

    event_days = _number(row.get("eventDays", row.get("event_days")))
    if event_days is not None and event_days >= 0:
        event_days -= (today - session).days
    event_status = "UNVERIFIED" if event_days is None or event_days < 0 else (
        "WITHIN_BUFFER" if event_days <= min_event_buffer_days else "OUTSIDE_BUFFER")
    if side == "BUY":
        entry, stop, target = (_number(row.get(key)) for key in ("triggerPrice", "stopLoss", "target3R"))
        if (not _true_flag(row.get("isTriggered")) or row.get("grade") not in ("A", "B")
                or any(value is None for value in (entry, stop, target))
                or not 0 < stop < entry < target or row.get("cashAction") in ("AVOID", "NO DATA")
                or event_status == "WITHIN_BUFFER"):
            return None
    return {"side": side, "date": session.isoformat(), "source": source,
            "event_status": event_status, "paper_eligible": False}


def classify(row,*,held_qty=0,today=None,min_event_buffer_days=14):
    now=today or datetime.now(ZoneInfo("Asia/Kolkata")).date()
    try:
        price=float(row.get("price") or row.get("close") or 0)
        safe=math.isfinite(price) and price>0
    except (TypeError,ValueError,OverflowError):safe=False
    src=str(row.get("source") or "").strip().lower()
    dated=str(row.get("asof") or row.get("bar_date_ist") or "")[:10]
    try:age=(now-date.fromisoformat(dated)).days
    except ValueError:age=9999
    if not safe or src not in PROVIDERS or not (0<=age<=7):
        return {"action":"NO DATA","reason":"No verified source-dated usable market research; never trade a reference listing", "paper_eligible":False}
    ext=str(row.get("extLabel") or row.get("ext_label") or "").upper()
    down=ext=="FALLING KNIFE" or str(row.get("trend") or "").lower()=="down" or _true_flag(row.get("isBigSelling",False))
    if held_qty>0:
        if down or (row.get("stopLoss") and price<float(row["stopLoss"])):
            return {"action":"SELL / EXIT REVIEW","reason":"Paper holding with bearish/stop-risk evidence; requires independent fresh quote and human approval", "paper_eligible":False}
        return {"action":"HOLD / MONITOR","reason":"Open paper holding; continue watching protection, trend and authentic quotes", "paper_eligible":False}
    if down:return {"action":"AVOID","reason":"Downtrend/distribution/falling-knife risk; no cash short suggested", "paper_eligible":False}
    # Broker/CSV/JSON adapters may supply boolean-looking strings. Python's
    # bool("false") is True, so parse the trigger as an explicit boolean.
    raw_trigger=row.get("isTriggered",row.get("is_triggered",False))
    trig=_true_flag(raw_trigger)
    grade=str(row.get("grade") or "-")
    setup=str(row.get("setupCode") or row.get("setup") or "")
    try:
        stop=float(row.get("stopLoss") or row.get("stop") or 0)
        entry=float(row.get("triggerPrice") or row.get("trigger") or 0)
        target=float(row.get("target3R") or row.get("target") or 0)
        valid=(all(math.isfinite(v) and v>0 for v in (entry,stop,target))
               and entry>stop and target>entry)
    except (TypeError,ValueError,OverflowError):valid=False
    # An identified event 0..buffer days away is NOT event-safe. Unknown, NaN,
    # negative and string placeholders never satisfy the permission contract.
    event_value=row.get("eventDays",row.get("event_days"))
    try:
        event_days=float(event_value)
        event_ok=math.isfinite(event_days) and event_days>float(min_event_buffer_days)
    except (ValueError,TypeError,OverflowError):
        event_ok=False
    if trig and grade in {"A","B"} and setup in SETUPS and valid and event_ok:
        return {"action":"BUY SETUP (RESEARCH)","reason":"Qualified dated setup outside the event buffer; research only, never an order", "paper_eligible":False}
    return {"action":"WAIT / WATCH","reason":("Event data missing, invalid or inside the 14-day buffer" if not event_ok else
        "No fully qualified trigger with confirmed risk plan"), "paper_eligible":False}
