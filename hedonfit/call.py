"""Runs one Hedonfit phone call, incoming or outgoing."""

import asyncio
import json
import logging
import os
import time
import uuid
from datetime import datetime, timedelta

from livekit import agents, api, rtc
from livekit.agents import Agent, RoomInputOptions
from livekit.plugins import noise_cancellation

from . import recording
from .desk import Desk, add_contact, clean_phone
from .prompting import load
from .store import make_store
from .tools import HedonfitTools

logger = logging.getLogger("hedonfit")

SUMMARY_PROMPT = """Read this phone call transcript and reply as JSON with two keys.
"call_summary": a short summary of the call.
"low_budget_price": The lowest budget or price in rupees that the client themselves mentioned for a garment, only if it is below 50000. Digits only, for example 40000. Words such as chalis hazaar mean 40000. Ignore prices said by the agent, dates, times, phone numbers and measurements. Ignore any amount about stitching charges or stitching price. If the client mentioned no such price, use 0.

Transcript:
"""


async def _variables(desk: Desk, agent: str, data: dict, phone: str) -> dict:
    if agent == "hedonfit_main":
        number = clean_phone(phone)
        saved = await desk.store.find("contacts", phone=number) if number else []
        name = saved[0]["name"] if saved else data.get("lead_name")
        return {"user_name": None if name == "there" else name, "user_phone": number}
    row = await desk.store.get("appointments", data["booking_id"])
    if not row:
        raise ValueError(f"No booking {data['booking_id']}")
    is_today = row["date"] == f"{desk.now():%Y-%m-%d}"
    return {
        "client_name": row["client_name"], "booking_id": row["id"],
        "appointment_date": row["date"], "appointment_time": row["time"],
        "appointment_day": "today" if is_today else f"on {row['date']}",
    }


async def _summary(lines: list) -> tuple:
    """(summary, low budget in rupees or None)."""
    try:
        from google import genai
        response = await genai.Client().aio.models.generate_content(
            model=os.getenv("HEDONFIT_SUMMARY_MODEL", "gemini-3.5-flash"),
            contents=SUMMARY_PROMPT + "\n".join(lines),
            config={"response_mime_type": "application/json"})
        parsed = json.loads(response.text)
        price = int(float(parsed.get("low_budget_price") or 0))
        return str(parsed.get("call_summary", "")), price if 0 < price < 50000 else None
    except Exception as exc:
        logger.warning("Call summary failed: %s", exc)
        return "", None


async def _save_call(session, desk: Desk, record: dict, recorder, saved: set, started: float) -> None:
    transcript = [{"role": m.role, "content": m.text_content} for m in session.history.items
                  if getattr(m, "type", "") == "message" and m.role in ("user", "assistant") and m.text_content]
    summary, low_budget = await _summary([f"{m['role']}: {m['content']}" for m in transcript])
    end = datetime.utcnow()
    try:
        await desk.store.insert("calls", {
            **record, "end_at": end.isoformat() + "Z", "duration": int(time.time() - started),
            "summary": summary, "low_budget": low_budget, "transcript": transcript,
            "recording_path": await recording.save(recorder), "booked_ids": sorted(saved)})
        logger.info("Call saved: %s turns, booked %s, low budget %s", len(transcript), sorted(saved), low_budget)
    except Exception as exc:
        logger.error("Could not save the call: %s", exc)


async def handle(ctx: agents.JobContext, data: dict, build_session) -> None:
    agent = data["agent"]
    browser = bool(data.get("browser"))
    dial = None if browser else data.get("phone_number")  # set for outgoing phone calls only
    direction = "browser" if browser else "outbound" if dial else "inbound"
    store = make_store()
    desk = await Desk.open(store, call_type=direction)
    booking_id = data.get("booking_id", "")
    await ctx.connect()

    if dial:
        trunk_id = os.getenv("OUTBOUND_TRUNK_ID")
        identity = f"sip_{dial}"
        try:
            if not trunk_id:
                raise RuntimeError("OUTBOUND_TRUNK_ID not set")
            # Start the model only after the client answers, or it idles out while ringing.
            await ctx.api.sip.create_sip_participant(api.CreateSIPParticipantRequest(
                room_name=ctx.room.name, sip_trunk_id=trunk_id, sip_call_to=dial,
                participant_identity=identity, wait_until_answered=True))
        except Exception as exc:
            logger.error("Dial failed: %s", exc)
            await desk.finish_call(agent, booking_id, answered=False)
            ctx.shutdown()
            return
        phone = dial
    else:
        try:
            caller = await asyncio.wait_for(ctx.wait_for_participant(), timeout=60)
        except asyncio.TimeoutError:
            await desk.finish_call(agent, booking_id, answered=False)
            ctx.shutdown()
            return
        identity = caller.identity
        phone = data.get("phone_number") if browser else caller.attributes.get("sip.phoneNumber", "")

    await desk.finish_call(agent, booking_id, answered=True)
    started = time.time()
    variables = await _variables(desk, agent, data, phone)
    instructions, greeting = load(agent, variables)
    greeting = data.get("message") or greeting
    name = variables.get("client_name") or variables.get("user_name") or ""
    record = {
        "id": uuid.uuid4().hex[:12], "agent": agent.removeprefix("hedonfit_"), "direction": direction,
        "phone": clean_phone(phone), "name": name, "appointment_id": booking_id or None,
        "start_at": datetime.utcnow().isoformat() + "Z", "transferred": False, "hidden": False,
    }
    tools = HedonfitTools(ctx, desk, agent, caller_phone=phone, booking_id=booking_id,
                          participant_identity=identity, browser=browser, record=record)
    session = build_session(tools=tools.build(), system_prompt=instructions, silence_ms=800)

    done = asyncio.Event()

    def _left(participant: rtc.RemoteParticipant):
        if participant.identity == identity:
            done.set()

    ctx.room.on("participant_disconnected", _left)
    ctx.room.on("disconnected", lambda *_: done.set())

    await session.start(
        room=ctx.room, agent=Agent(instructions=instructions), record=False,
        # close_on_disconnect off: SIP audio blips must not end the call.
        room_input_options=RoomInputOptions(
            noise_cancellation=noise_cancellation.BVC() if browser else noise_cancellation.BVCTelephony(),
            close_on_disconnect=False))
    recorder = await recording.start(session, record["id"])

    async def _finish():
        await add_contact(store, name, phone)
        await _save_call(session, desk, record, recorder, tools.saved, started)

    ctx.add_shutdown_callback(_finish)

    await session.generate_reply(
        instructions=f"The call has just been answered. Say exactly this, then wait: {greeting}")
    try:
        await asyncio.wait_for(done.wait(), timeout=1800)
    except asyncio.TimeoutError:
        logger.warning("Call reached the 30 minute limit")
    await session.aclose()
    ctx.shutdown()
