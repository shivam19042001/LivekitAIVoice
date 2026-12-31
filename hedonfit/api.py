"""The dashboard's backend.  Run: uvicorn hedonfit.api:app --port 8000"""

import hmac
import logging
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

from . import recording
from .config import StudioConfig
from .desk import Desk, add_contact, clean_phone, load_config
from .dispatch import browser_call, dispatch, livekit_problem
from .outbound import run_due_calls
from .store import LIVE, get_value, make_store, set_value

load_dotenv(".env")
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("hedonfit")

STATUSES = ("booked", "confirmed", "visited", "cancelled", "no_show", "pending", "needs_followup")


def on(name: str, default: str) -> bool:
    return (os.getenv(name) or default).lower() == "true"


@asynccontextmanager
async def lifespan(_app):
    scheduler = None
    # Off by default: this dials real clients.
    if on("HEDONFIT_OUTBOUND_CALLS", "false"):
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        scheduler = AsyncIOScheduler()
        scheduler.add_job(run_due_calls, "interval", minutes=1)
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


def signed_in(x_dashboard_password: str = Header("")):
    password = os.getenv("DASHBOARD_PASSWORD", "")
    if not password:
        raise HTTPException(503, "Set DASHBOARD_PASSWORD in .env and restart the backend.")
    if not hmac.compare_digest(x_dashboard_password.encode(), password.encode()):
        raise HTTPException(401, "Wrong password")


app = FastAPI(title="Hedonfit Dashboard API", lifespan=lifespan, dependencies=[Depends(signed_in)])


@app.exception_handler(Exception)
async def _unexpected(_request: Request, exc: Exception):
    logger.exception("Request failed")
    text = str(exc)
    if "PGRST205" in text:
        text = "The database tables are missing. Run hedonfit/schema.sql in the Supabase SQL Editor."
    return JSONResponse({"detail": text[:300]}, 500, headers={"Access-Control-Allow-Origin": "*"})


app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


async def open_desk() -> Desk:
    return await Desk.open(make_store(), source="dashboard", call_type="manual")


def result_or_400(result: str):
    """Desk answers are sentences; turn a refusal into an error for the screen."""
    if "success: false" in result.lower():
        raise HTTPException(400, result.split("false. ", 1)[1])
    return {"ok": True, "message": result}


def _require_phone(phone: str) -> str:
    number = clean_phone(phone)
    if not number:
        raise HTTPException(400, "Enter a ten digit mobile number.")
    return number


def _require_livekit():
    if problem := livekit_problem():
        raise HTTPException(400, problem)


# ── Appointments ─────────────────────────────────────────────────────────────

def _reminder_label(desk: Desk, row: dict) -> str:
    state, now = row["reminder_state"], f"{desk.now():%Y-%m-%dT%H:%M}"
    if state == "set" and f"{row['date']}T{row['time']}" <= now:
        return "missed"
    if state == "requested" and row["reminder_at"] < f"{desk.now() - timedelta(minutes=10):%Y-%m-%dT%H:%M}":
        return "unknown"
    return state


def _view(desk: Desk, row: dict) -> dict:
    return {
        **{k: row[k] for k in ("id", "client_name", "phone", "date", "occasion", "notes", "status",
                               "source", "call_type", "created_at", "cancelled_by")},
        "booking_id": row["id"], "time": row["time"] or "", "low_budget": row["budget"],
        "reminder": _reminder_label(desk, row), "reminder_time": row["reminder_time"] or "",
        "next_call": desk.next_call(row),
    }


@app.get("/api/stats")
async def stats():
    desk = await open_desk()
    rows = await desk.appointments()
    today = f"{desk.now():%Y-%m-%d}"
    occasions: dict = {}
    for r in rows:
        if r["status"] != "cancelled":
            name = (r["occasion"] or "Not given").strip().capitalize()
            occasions[name] = occasions.get(name, 0) + 1
    return {
        "today": sum(r["date"] == today and r["status"] != "cancelled" for r in rows),
        "upcoming": sum(r["date"] >= today and r["status"] in LIVE + ("pending",) for r in rows),
        "total": len(rows),
        "ai": sum(r["source"] == "voice_agent" for r in rows),
        "cancelled": sum(r["status"] == "cancelled" for r in rows),
        "no_show": sum(r["status"] == "no_show" for r in rows),
        "by_occasion": occasions,
        "test_mode": on("HEDONFIT_TEST_MODE", "true"),
    }


@app.get("/api/appointments")
async def list_appointments(date: str = "", status: str = "", q: str = ""):
    desk = await open_desk()
    filters = {k: v for k, v in (("date", date), ("status", status)) if v}
    rows = await desk.appointments(**filters)
    if q.strip():
        needle = q.strip().lower()
        rows = [r for r in rows if needle in r["client_name"].lower() or needle in r["phone"]]
    rows.sort(key=lambda r: (r["date"], r["time"] or ""), reverse=True)
    return [_view(desk, r) for r in rows[:500]]


class Appointment(BaseModel):
    client_name: str
    phone: str
    date: str
    time: str
    occasion: str = ""


@app.post("/api/appointments")
async def add_appointment(a: Appointment):
    desk = await open_desk()
    return result_or_400(await desk.book(a.client_name, a.phone, a.date, a.time, a.occasion))


class Status(BaseModel):
    status: str


@app.patch("/api/appointments/{booking_id}/status")
async def change_status(booking_id: str, body: Status):
    if body.status not in STATUSES:
        raise HTTPException(400, "Unknown status.")
    if problem := await (await open_desk()).set_status(booking_id, body.status):
        raise HTTPException(400, problem)
    return {"ok": True}


class When(BaseModel):
    date: str
    time: str


@app.patch("/api/appointments/{booking_id}/reschedule")
async def reschedule(booking_id: str, body: When):
    return result_or_400(await (await open_desk()).reschedule(booking_id, body.date, body.time))


class Notes(BaseModel):
    notes: str


@app.patch("/api/appointments/{booking_id}/notes")
async def set_notes(booking_id: str, body: Notes):
    if not await make_store().update("appointments", booking_id, {"notes": body.notes[:1000]}):
        raise HTTPException(404, "Appointment not found.")
    return {"ok": True}


class ReminderTime(BaseModel):
    time: str


@app.patch("/api/appointments/{booking_id}/reminder-time")
async def reminder_time(booking_id: str, body: ReminderTime):
    return result_or_400(await (await open_desk()).set_reminder(booking_id, body.time))


@app.get("/api/appointments/{booking_id}/calls")
async def appointment_calls(booking_id: str):
    store = make_store()
    row = await store.get("appointments", booking_id)
    if not row:
        raise HTTPException(404, "Appointment not found.")
    calls = await store.find("calls", phone=row["phone"], hidden=False)
    calls.sort(key=lambda c: c["start_at"], reverse=True)
    return [{**_call_view(c, {}), "booked_here": booking_id in (c["booked_ids"] or [])} for c in calls]


# ── Calls ────────────────────────────────────────────────────────────────────

def _call_view(call: dict, appointments: dict) -> dict:
    return {
        **{k: call[k] for k in ("id", "agent", "direction", "phone", "name", "duration",
                                "summary", "low_budget", "transferred")},
        "start": call["start_at"], "end": call["end_at"], "has_recording": bool(call["recording_path"]),
        "appointments": [appointments[i] for i in call["booked_ids"] or [] if i in appointments],
    }


@app.get("/api/calls")
async def list_calls():
    desk = await open_desk()
    since = (datetime.utcnow() - timedelta(days=30)).isoformat()
    calls = await desk.store.find("calls", since=("start_at", since), hidden=False)
    calls.sort(key=lambda c: c["start_at"], reverse=True)
    booked = {r["id"]: _view(desk, r) for r in await desk.appointments()}
    return [_call_view(c, booked) for c in calls]


async def _call(call_id: str) -> dict:
    call = await make_store().get("calls", call_id)
    if not call or call["hidden"]:
        raise HTTPException(404, "Call not found.")
    return call


@app.delete("/api/calls")
async def hide_call(id: str):
    """Hides the call and the appointments booked in it. Nothing is erased."""
    store = make_store()
    call = await _call(id)
    for booking_id in call["booked_ids"] or []:
        await store.update("appointments", booking_id, {"hidden": True})
    await store.update("calls", id, {"hidden": True})
    return {"ok": True}


@app.get("/api/calls/transcript")
async def transcript(id: str):
    return {"messages": (await _call(id))["transcript"] or []}


@app.get("/api/calls/recording")
async def call_recording(id: str):
    call = await _call(id)
    if not call["recording_path"]:
        raise HTTPException(404, "No recording for this call.")
    return Response(await recording.read(call["recording_path"]), media_type="audio/ogg")


class OutgoingCall(BaseModel):
    name: str = ""
    phone: str
    message: str = ""


@app.post("/api/call")
async def call_now(body: OutgoingCall):
    """A real phone call through Vobiz."""
    number = _require_phone(body.phone)
    _require_livekit()
    if not os.getenv("OUTBOUND_TRUNK_ID"):
        raise HTTPException(400, "Phone calling is not set up yet (no Vobiz trunk). Use Test Call instead.")
    store = make_store()
    saved = await store.find("contacts", phone=number)
    name = saved[0]["name"] if saved else body.name.strip()
    await add_contact(store, name, number)
    await dispatch({"agent": "hedonfit_main", "phone_number": f"+91{number}",
                    "lead_name": name or None, "message": body.message.strip()})
    return {"ok": True}


# ── Browser test calls ───────────────────────────────────────────────────────

def _require_test_mode():
    if not on("HEDONFIT_TEST_MODE", "true"):
        raise HTTPException(403, "Test calls are switched off.")


class BrowserCall(BaseModel):
    name: str = ""
    phone: str = ""


@app.post("/api/browser-call")
async def start_browser_call(body: BrowserCall):
    """Talk to the main agent from this browser, as if ringing from the given number."""
    _require_test_mode()
    _require_livekit()
    number = _require_phone(body.phone) if body.phone.strip() else ""
    return await browser_call({"agent": "hedonfit_main", "phone_number": number,
                               "lead_name": body.name.strip() or None})


@app.post("/api/scheduled-calls/{booking_id}/run")
async def run_scheduled_call(booking_id: str):
    """Hear a reminder or confirmation call now, in the browser."""
    _require_test_mode()
    _require_livekit()
    desk = await open_desk()
    row = await desk.store.get("appointments", booking_id)
    pending = row and desk.next_call(row)
    if not pending:
        raise HTTPException(400, "No reminder or confirmation call is due for this appointment.")
    agent = f"hedonfit_{pending['kind']}"
    if not await desk.claim_call(agent, row):
        raise HTTPException(409, "That call is already being placed.")
    return await browser_call({"agent": agent, "booking_id": booking_id, "phone_number": row["phone"]})


# ── Contacts, receptionist, settings ─────────────────────────────────────────

class Person(BaseModel):
    name: str
    phone: str


async def _contact_fields(person: Person, ignore_id: str = "") -> dict:
    number = _require_phone(person.phone)
    if not person.name.strip():
        raise HTTPException(400, "Enter a name.")
    if any(c["id"] != ignore_id for c in await make_store().find("contacts", phone=number)):
        raise HTTPException(400, "That number is already saved under another contact.")
    return {"name": person.name.strip(), "phone": number}


@app.get("/api/contacts")
async def list_contacts():
    return sorted(await make_store().find("contacts"), key=lambda c: c["name"].lower())


@app.post("/api/contacts")
async def add_person(person: Person):
    row = {"id": uuid.uuid4().hex[:10], **await _contact_fields(person)}
    await make_store().insert("contacts", row)
    return row


@app.put("/api/contacts/{contact_id}")
async def edit_person(contact_id: str, person: Person):
    if not await make_store().update("contacts", contact_id, await _contact_fields(person, contact_id)):
        raise HTTPException(404, "Contact not found.")
    return {"ok": True}


@app.delete("/api/contacts/{contact_id}")
async def delete_person(contact_id: str):
    await make_store().delete("contacts", contact_id)
    return {"ok": True}


@app.get("/api/receptionist")
async def get_receptionist():
    return await get_value(make_store(), "receptionist") or {"name": "", "phone": ""}


@app.put("/api/receptionist")
async def set_receptionist(person: Person):
    value = {"name": person.name.strip(), "phone": _require_phone(person.phone)}
    await set_value(make_store(), "receptionist", value)
    return value


@app.delete("/api/receptionist")
async def remove_receptionist():
    await make_store().delete("settings", "receptionist")
    return {"ok": True}


@app.get("/api/settings")
async def get_settings():
    return (await load_config(make_store())).to_dict()


@app.put("/api/settings")
async def save_settings(data: dict):
    try:
        config = StudioConfig.from_dict(data)
        config.slot_minutes, config.capacity, config.retry_minutes = (
            int(config.slot_minutes), int(config.capacity), int(config.retry_minutes))
        config.days = sorted({int(d) for d in config.days})
    except (TypeError, ValueError):
        raise HTTPException(400, "Fill in every number.")
    if problem := config.validate():
        raise HTTPException(400, problem)
    await set_value(make_store(), "studio", config.to_dict())
    return config.to_dict()
