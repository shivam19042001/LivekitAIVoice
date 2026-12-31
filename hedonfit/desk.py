"""Booking rules. Every method returns the text the voice model receives."""

import re
import uuid
from datetime import datetime, timedelta
from typing import Callable

from .config import StudioConfig, now_ist, to_hhmm, to_minutes
from .store import LIVE, SlotTaken, get_value, set_value

PLACEHOLDER_NAMES = {"", "unknown", "none", "null", "your name", "अज्ञात", "અજ્ઞાત"}
IST_OFFSET = timedelta(hours=5, minutes=30)
ACTIVE = ("booked", "confirmed", "pending", "needs_followup")


def clean_phone(phone: str) -> str:
    """Last ten digits, or '' when there are fewer than ten."""
    digits = re.sub(r"\D", "", phone or "")
    return digits[-10:] if len(digits) >= 10 else ""


def is_none(value) -> bool:
    return value is None or str(value).strip().lower() in ("", "none", "null", "unknown")


def _ok(message: str) -> str:
    return f"Success: true. {message}"


def _fail(message: str) -> str:
    return f"Success: false. {message}"


async def load_config(store) -> StudioConfig:
    return StudioConfig.from_dict(await get_value(store, "studio", {}))


async def add_contact(store, name: str, phone: str) -> None:
    """Numbers from bookings and calls are kept once; an existing name is never replaced."""
    phone = clean_phone(phone)
    if phone and str(name or "").strip().lower() not in PLACEHOLDER_NAMES:
        if not await store.find("contacts", phone=phone):
            await store.insert("contacts", {"id": uuid.uuid4().hex[:10], "name": name.strip(), "phone": phone})


class Desk:
    def __init__(self, store, config: StudioConfig = None, now: Callable[[], datetime] = now_ist,
                 source: str = "voice_agent", call_type: str = ""):
        self.store = store
        self.config = config or StudioConfig()
        self.now = now
        self.source = source
        self.call_type = call_type

    @classmethod
    async def open(cls, store, **kwargs) -> "Desk":
        """A desk using the settings saved on the dashboard."""
        return cls(store, await load_config(store), **kwargs)

    async def appointments(self, **equals) -> list:
        return await self.store.find("appointments", hidden=False, **equals)

    # ── Dates ────────────────────────────────────────────────────────────────

    def today(self) -> str:
        now = self.now()

        def label(d):
            return f"{d:%Y-%m-%d}, {d:%A}"

        week = "; ".join(label(now + timedelta(days=i)) for i in range(1, 8))
        return (
            f"Today is {now:%Y-%m-%d}, {now:%A}. Tomorrow is {label(now + timedelta(days=1))}. "
            f"Day after tomorrow is {label(now + timedelta(days=2))}. Time now is {now:%H:%M}. "
            f"Next seven days: {week}. Default reminder call time: {self.config.reminder_time}."
        )

    # ── Slots ────────────────────────────────────────────────────────────────

    async def _free_slots(self, date: str, ignore_id: str = "") -> list:
        seats: dict = {}
        for r in await self.appointments(date=date):
            if r["status"] in LIVE and r["id"] != ignore_id:
                seats[r["time"]] = seats.get(r["time"], 0) + 1
        now = self.now()
        today, clock = f"{now:%Y-%m-%d}", f"{now:%H:%M}"
        return [s for s in self.config.slots()
                if seats.get(s, 0) < self.config.capacity and (date > today or (date == today and s > clock))]

    async def _slot_problem(self, date: str, time, ignore_id: str = "") -> tuple:
        """(reason or '', free times on that day)."""
        try:
            day = datetime.strptime(date, "%Y-%m-%d")
            minutes = None if is_none(time) else to_minutes(time)
        except ValueError:
            return "The date or time was not understood. Use YYYY-MM-DD and HH:MM.", []
        now = self.now()
        if day.date() < now.date():
            return "That date has already passed.", []
        if day.weekday() not in self.config.days:
            return f"The studio is closed on {day:%A}.", []
        free = await self._free_slots(date, ignore_id)
        if minutes is None:
            return ("" if free else "There is no free time on that day."), free
        hhmm = to_hhmm(minutes)
        if day.date() == now.date() and hhmm <= f"{now:%H:%M}":
            return "That time has already passed.", free
        if hhmm not in self.config.slots():
            return "Appointments are given at fixed times within studio hours.", free
        if hhmm not in free:
            return f"{hhmm} is already booked.", free
        return "", free

    @staticmethod
    def _alternatives(time, free: list) -> str:
        if not free:
            return " There is no free time on that day."
        listed = f" Free times that day: {', '.join(free)}."
        if is_none(time):
            return listed
        try:
            wanted = to_hhmm(to_minutes(time))
        except ValueError:
            return listed
        before = max((s for s in free if s < wanted), default="none")
        after = min((s for s in free if s > wanted), default="none")
        return f" Nearest free time before: {before}. Nearest free time after: {after}.{listed}"

    async def check_slots(self, date: str, time: str = "none", ignore_id: str = "") -> str:
        reason, free = await self._slot_problem(date, time, ignore_id)
        if reason:
            return f"Available: false. {reason}{self._alternatives(time, free)}"
        if is_none(time):
            c = self.config
            brk = f", with a break from {c.break_start} to {c.break_end}" if c.break_start else ""
            return (f"Available: true. The studio is open from {c.open} to {c.close}{brk}. "
                    f"Free times: {', '.join(free)}.")
        return "Available: true. That time is free."

    # ── Booking ──────────────────────────────────────────────────────────────

    def _row(self, name, phone, date, time, occasion, status, budget=None) -> dict:
        return {
            "id": uuid.uuid4().hex[:10], "client_name": name.strip(), "phone": clean_phone(phone),
            "date": date, "time": time, "occasion": occasion or "", "budget": budget, "status": status,
            "seat": 0, "notes": "", "source": self.source, "call_type": self.call_type,
            "cancelled_by": None, "hidden": False, "reminder_state": "", "reminder_time": None,
            "reminder_at": None, "confirm_state": "", "confirm_tries": 0, "confirm_at": None,
            "created_at": (self.now() - IST_OFFSET).isoformat() + "Z",  # stored as UTC
        }

    async def _take_seat(self, write) -> None:
        """Try each seat in the slot; the database refuses one that is already used."""
        for seat in range(self.config.capacity):
            try:
                return await write(seat)
            except SlotTaken:
                if seat == self.config.capacity - 1:
                    raise

    @staticmethod
    def _client_problem(name: str, phone: str) -> str:
        if str(name or "").strip().lower() in PLACEHOLDER_NAMES:
            return "The client's name is missing. Ask for it first."
        if not clean_phone(phone):
            return "A ten digit mobile number is missing. Ask for it first."
        return ""

    async def book(self, name: str, phone: str, date: str, time: str, occasion: str) -> str:
        problem = self._client_problem(name, phone)
        if problem:
            return f"Booking success: false. {problem}"
        reason, free = await self._slot_problem(date, time)
        if is_none(time):
            reason = "A time is needed for this booking."
        if not reason:
            row = self._row(name, phone, date, to_hhmm(to_minutes(time)), occasion, "booked")
            try:
                await self._take_seat(lambda seat: self.store.insert("appointments", {**row, "seat": seat}))
                await add_contact(self.store, name, phone)
                return f"Booking success: true. Booked {date} at {row['time']}. booking_id: {row['id']}"
            except SlotTaken:
                reason, free = f"{time} is already booked.", await self._free_slots(date)
        return f"Booking success: false. {reason}{self._alternatives(time, free)}"

    async def book_pending(self, name: str, phone: str, date: str, occasion: str, budget: str = "none") -> str:
        problem = self._client_problem(name, phone)
        if not problem:
            problem, _ = await self._slot_problem(date, "none")
        if problem:
            return _fail(problem)
        digits = re.sub(r"\D", "", str(budget or ""))
        row = self._row(name, phone, date, None, occasion, "pending", int(digits) if int(digits or 0) else None)
        await self.store.insert("appointments", row)
        await add_contact(self.store, name, phone)
        return _ok(f"Saved for {date}, time to be confirmed. booking_id: {row['id']}")

    def _is_upcoming(self, row: dict) -> bool:
        now = self.now()
        today = f"{now:%Y-%m-%d}"
        if row["status"] not in ACTIVE or row["date"] < today:
            return False
        return row["date"] > today or not row["time"] or row["time"] > f"{now:%H:%M}"

    async def upcoming(self, phone: str) -> list:
        phone = clean_phone(phone)
        if not phone:
            return []
        rows = [r for r in await self.appointments(phone=phone) if self._is_upcoming(r)]
        return sorted(rows, key=lambda r: (r["date"], r["time"] or ""))

    async def find(self, phone: str) -> str:
        rows = await self.upcoming(phone)
        if not rows:
            return _fail("No upcoming appointment for this number.")
        listed = "; ".join(
            f"booking_id {r['id']}: {r['date']} at {r['time'] or 'time not yet fixed'}, "
            f"under the name {r['client_name']}" for r in rows)
        return _ok(listed)

    async def _active(self, booking_id: str):
        row = await self.store.get("appointments", str(booking_id).strip())
        return row if row and not row["hidden"] and row["status"] in ACTIVE else None

    # ── Reminder ─────────────────────────────────────────────────────────────

    def _reminder_for(self, date: str, time: str, wanted) -> tuple:
        """(HH:MM or '', reason). A default time that no longer works becomes an hour before."""
        try:
            chosen = None if is_none(wanted) else to_hhmm(to_minutes(wanted))
        except ValueError:
            return "", "The reminder time was not understood."
        now = self.now()
        if chosen is None:
            chosen = self.config.reminder_time
            if chosen >= time or f"{date} {chosen}" <= f"{now:%Y-%m-%d %H:%M}":
                chosen = to_hhmm(max(to_minutes(time) - 60, 0))
        if chosen >= time:
            return "", f"The reminder time must be earlier than the appointment at {time}."
        if f"{date} {chosen}" <= f"{now:%Y-%m-%d %H:%M}":
            return "", f"That time has already passed. Choose a time later than now and earlier than {time}."
        return chosen, ""

    async def set_reminder(self, booking_id: str, time: str = "none") -> str:
        row = await self._active(booking_id)
        if not row:
            return _fail("No such upcoming appointment.")
        if row["time"]:
            chosen, reason = self._reminder_for(row["date"], row["time"], time)
            if reason:
                return _fail(reason)
        else:
            try:
                chosen = self.config.reminder_time if is_none(time) else to_hhmm(to_minutes(time))
            except ValueError:
                return _fail("The reminder time was not understood.")
        await self.store.update("appointments", row["id"], {
            "reminder_state": "set", "reminder_time": chosen, "reminder_at": None})
        return _ok(f"Reminder call set at {chosen} on {row['date']}.")

    async def _move(self, row: dict, date: str, time: str) -> str:
        """Put an appointment on a free slot and carry its reminder across."""
        reason, free = await self._slot_problem(date, time, row["id"])
        if is_none(time):
            reason = "A time is needed."
        if reason:
            return _fail(reason + self._alternatives(time, free))
        time = to_hhmm(to_minutes(time))
        fields = {"date": date, "time": time,
                  "status": "confirmed" if row["status"] == "confirmed" else "booked"}
        note = ""
        if row["reminder_state"]:
            chosen, problem = self._reminder_for(date, time, row["reminder_time"])
            if problem:
                chosen, problem = self._reminder_for(date, time, "none")
            fields.update(reminder_state="set" if chosen else "not_possible",
                          reminder_time=chosen or row["reminder_time"], reminder_at=None)
            note = (f" A reminder call is set at {chosen} on {date}." if chosen
                    else " A reminder call cannot be arranged.")
        try:
            await self._take_seat(lambda seat: self.store.update("appointments", row["id"], {**fields, "seat": seat}))
        except SlotTaken:
            return _fail(f"{time} is already booked." + self._alternatives(time, await self._free_slots(date, row["id"])))
        return _ok(f"Saved for {date} at {time}.{note}")

    async def reschedule(self, booking_id: str, date: str, time: str) -> str:
        row = await self._active(booking_id)
        if not row:
            return _fail("No such upcoming appointment.")
        return await self._move(row, date, time)

    async def confirm_time(self, booking_id: str, time: str) -> str:
        row = await self._active(booking_id)
        if not row:
            return _fail("No such upcoming appointment.")
        return await self._move(row, row["date"], time)

    async def cancel(self, booking_id: str, by: str = "client") -> str:
        row = await self._active(booking_id)
        if not row:
            return _fail("No such upcoming appointment.")
        await self.store.update("appointments", row["id"], {"status": "cancelled", "cancelled_by": by})
        return _ok("The appointment is cancelled.")

    async def set_status(self, booking_id: str, status: str) -> str:
        """Any status, chosen by the team on the dashboard. Returns a problem or ''."""
        row = await self.store.get("appointments", booking_id)
        if not row:
            return "Appointment not found."
        if status in LIVE and not row["time"]:
            return "Set a time first with Reschedule."
        fields = {"status": status, "cancelled_by": "team" if status == "cancelled" else None}
        if status == "pending":
            fields["time"] = None
        try:
            await self._take_seat(lambda seat: self.store.update("appointments", booking_id, {**fields, "seat": seat}))
        except SlotTaken:
            return "That time slot is already full."
        return ""

    # ── Outbound calls ───────────────────────────────────────────────────────

    def next_call(self, row: dict):
        """The reminder or confirmation call still to be made for a row, or None."""
        if row["hidden"] or row["date"] < f"{self.now():%Y-%m-%d}":
            return None
        if row["status"] in ("booked", "confirmed") and row["reminder_state"] in ("set", "requested"):
            return {"id": row["id"], "kind": "reminder", "state": row["reminder_state"],
                    "tries": int(row["reminder_state"] == "requested"),
                    "due_at": f"{row['date']}T{row['reminder_time']}"}
        # Low-budget enquiries are confirmed by the team, not by an AI call.
        if row["status"] == "pending" and not row["budget"] and row["confirm_state"] != "done":
            due = f"{row['date']}T{self.config.pending_call_time}"
            if row["confirm_state"] == "missed":
                if row["confirm_tries"] >= 2:
                    return None
                due = self._retry_at(row)
            return {"id": row["id"], "kind": "confirm", "state": row["confirm_state"] or "set",
                    "tries": row["confirm_tries"], "due_at": due}
        return None

    def _retry_at(self, row: dict) -> str:
        last = datetime.fromisoformat(row["confirm_at"])
        return f"{last + timedelta(minutes=self.config.retry_minutes):%Y-%m-%dT%H:%M}"

    async def due_calls(self) -> list:
        """(agent, row) for each call that should be placed now."""
        now = self.now()
        today, clock = f"{now:%Y-%m-%d}", f"{now:%H:%M}"
        out = []
        for row in await self.appointments(date=today):
            call = self.next_call(row)
            if not call or call["state"] == "requested" or call["due_at"] > f"{today}T{clock}":
                continue
            if call["kind"] == "reminder":
                if clock < row["time"]:
                    out.append(("hedonfit_reminder", row))
            # Not on the day it was booked, and only while the studio is open.
            elif self._booked_before_today(row) or row["source"] == "dashboard":
                if clock < self.config.close:
                    out.append(("hedonfit_confirm", row))
        return out

    def _booked_before_today(self, row: dict) -> bool:
        created = datetime.fromisoformat(row["created_at"].rstrip("Z")) + IST_OFFSET
        return created.date() < self.now().date()

    async def claim_call(self, agent: str, row: dict) -> bool:
        """Mark a call as being placed, so it is never dialled twice."""
        stamp = f"{self.now():%Y-%m-%dT%H:%M}"
        if agent == "hedonfit_reminder":
            return await self.store.update("appointments", row["id"],
                {"reminder_state": "requested", "reminder_at": stamp},
                expect={"reminder_state": row["reminder_state"]})
        return await self.store.update("appointments", row["id"],
            {"confirm_state": "requested", "confirm_at": stamp, "confirm_tries": row["confirm_tries"] + 1},
            expect={"confirm_tries": row["confirm_tries"]})

    async def finish_call(self, agent: str, booking_id: str, answered: bool) -> None:
        field = {"hedonfit_reminder": "reminder_state", "hedonfit_confirm": "confirm_state"}.get(agent)
        if field and booking_id:
            await self.store.update("appointments", booking_id, {field: "done" if answered else "missed"})
