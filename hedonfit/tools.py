"""The functions each Hedonfit agent can call during a phone call."""

import logging
import os
from typing import Optional

from livekit import agents, api
from livekit.agents import RunContext, llm

from .desk import Desk, clean_phone
from .store import get_value

logger = logging.getLogger("hedonfit")

TOOLS = {
    "hedonfit_main": [
        "get_today", "check_slots", "book_appointment", "book_pending_appointment",
        "find_my_appointments", "set_reminder", "reschedule_appointment",
        "cancel_appointment", "call_transfer", "end_call",
    ],
    "hedonfit_reminder": [
        "check_slots", "reschedule_appointment", "cancel_appointment", "call_transfer", "end_call",
    ],
    "hedonfit_confirm": [
        "check_slots", "confirm_appointment_time", "cancel_appointment", "call_transfer", "end_call",
    ],
}


class HedonfitTools:
    def __init__(self, ctx: agents.JobContext, desk: Desk, agent: str, caller_phone: str = "",
                 booking_id: str = "", participant_identity: str = "", browser: bool = False,
                 record: dict = None):
        self.ctx = ctx
        self.desk = desk
        self.agent = agent
        self.phone = clean_phone(caller_phone)
        self.booking_id = booking_id  # fixed for reminder and confirmation calls
        self.participant_identity = participant_identity
        self.browser = browser
        self.record = record if record is not None else {}  # this call's history entry
        self.saved: set = set()  # booking ids created in this call

    def build(self) -> list:
        return [getattr(self, name) for name in TOOLS[self.agent]]

    async def _target(self, booking_id: str) -> Optional[str]:
        """The booking this call is allowed to touch, or None."""
        if self.booking_id:
            return self.booking_id
        booking_id = str(booking_id).strip()
        if booking_id in self.saved:
            return booking_id
        mine = {r["id"] for r in await self.desk.upcoming(self.phone)}
        return booking_id if booking_id in mine else None

    async def _run(self, action) -> str:
        try:
            return await action
        except Exception:
            logger.exception("Tool failed")
            return "Success: false. The system could not be reached."

    async def _on_booking(self, booking_id: str, action) -> str:
        async def run():
            target = await self._target(booking_id)
            if not target:
                return "Success: false. No such appointment for this number."
            return await action(target)
        return await self._run(run())

    def _remember(self, result: str) -> str:
        if "booking_id: " in result:
            self.saved.add(result.rsplit("booking_id: ", 1)[1].strip())
        return result

    @llm.function_tool
    async def get_today(self) -> str:
        """Gives today's date, the coming days, the time now and the default reminder call time."""
        return self.desk.today()

    @llm.function_tool
    async def check_slots(self, date: str, time: str = "none", booking_id: str = "none") -> str:
        """
        Check whether a date and time is free.
        date: YYYY-MM-DD. time: HH:MM in 24-hour format, or none to check only the day.
        booking_id: the appointment being moved, or none.
        """
        return await self._run(self.desk.check_slots(date, time, self.booking_id or booking_id))

    @llm.function_tool
    async def book_appointment(self, client_name: str, phone: str, date: str, time: str, occasion: str) -> str:
        """
        Save a confirmed appointment. date: YYYY-MM-DD. time: HH:MM 24-hour. phone: digits only.
        """
        self.phone = self.phone or clean_phone(phone)
        return self._remember(await self._run(
            self.desk.book(client_name, self.phone, date, time, occasion)))

    @llm.function_tool
    async def book_pending_appointment(self, client_name: str, phone: str, date: str,
                                       occasion: str, budget: str = "none") -> str:
        """
        Saves an appointment that has a date but no time. Use when the client cannot decide the
        time, or when the client's budget is below fifty thousand rupees (send that amount as
        budget, digits only). date: YYYY-MM-DD.
        """
        self.phone = self.phone or clean_phone(phone)
        return self._remember(await self._run(
            self.desk.book_pending(client_name, self.phone, date, occasion, budget)))

    @llm.function_tool
    async def find_my_appointments(self, phone: str) -> str:
        """
        Finds the upcoming appointments of the client's own number. Use when the client asks
        about, wants to change or cancel, or wants a reminder for an earlier booking.
        phone: digits only.
        """
        # The caller's own number always wins, so nobody can look up someone else.
        self.phone = self.phone or clean_phone(phone)
        return await self._run(self.desk.find(self.phone))

    @llm.function_tool
    async def set_reminder(self, booking_id: str, time: str = "none") -> str:
        """
        Arranges a reminder call on the day of a saved appointment. Use only when the client asks.
        time: HH:MM 24-hour, or none if the client did not name one.
        """
        return await self._on_booking(booking_id, lambda b: self.desk.set_reminder(b, time))

    @llm.function_tool
    async def reschedule_appointment(self, date: str, time: str, booking_id: str = "none") -> str:
        """
        Moves an appointment to a time the client agreed to, after it was checked as free.
        date: YYYY-MM-DD. time: HH:MM 24-hour.
        """
        return await self._on_booking(booking_id, lambda b: self.desk.reschedule(b, date, time))

    @llm.function_tool
    async def confirm_appointment_time(self, time: str) -> str:
        """Saves the time the client agreed to. time: HH:MM 24-hour."""
        return await self._on_booking("", lambda b: self.desk.confirm_time(b, time))

    @llm.function_tool
    async def cancel_appointment(self, booking_id: str = "none") -> str:
        """Cancels an appointment after the client agrees."""
        return await self._on_booking(booking_id, self.desk.cancel)

    @llm.function_tool
    async def call_transfer(self, context: RunContext) -> Optional[str]:
        """Transfers the call to the receptionist. Say the connecting line before using this."""
        saved = await get_value(self.desk.store, "receptionist") or {}
        number = (f"+91{saved['phone']}" if saved.get("phone")
                  else os.getenv("HEDONFIT_RECEPTIONIST_NUMBER") or os.getenv("DEFAULT_TRANSFER_NUMBER", ""))
        if self.browser:
            self.record["transferred"] = True
            return ("This is a browser test, so no real transfer is made. Say in one short sentence "
                    "that the call would now go to the receptionist.")
        if not (number and self.participant_identity):
            return "Transfer failed: no receptionist number is set up."
        await context.wait_for_playout()
        domain = os.getenv("VOBIZ_SIP_DOMAIN", "")
        destination = f"sip:{number}@{domain}" if domain else f"tel:{number}"
        try:
            await self.ctx.api.sip.transfer_sip_participant(api.TransferSIPParticipantRequest(
                room_name=self.ctx.room.name, participant_identity=self.participant_identity,
                transfer_to=destination, play_dialtone=False))
        except Exception:
            logger.exception("Transfer failed")
            return "Transfer failed."
        self.record["transferred"] = True
        return None  # no reply: the call now belongs to the client and the receptionist

    @llm.function_tool
    async def end_call(self, context: RunContext) -> Optional[str]:
        """Hangs up. Use only after the closing line or a voicemail message has been said."""
        await context.wait_for_playout()
        await self.ctx.api.room.delete_room(api.DeleteRoomRequest(room=self.ctx.room.name))
        return None
