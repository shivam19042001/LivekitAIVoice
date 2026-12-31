"""Run: python -m unittest discover tests"""

import os
import unittest
from datetime import datetime, timedelta

from fastapi.testclient import TestClient

from hedonfit.api import app
from hedonfit.config import StudioConfig, now_ist
from hedonfit.desk import Desk
from hedonfit.prompting import FILES, load
from hedonfit.store import MemoryStore, make_store, set_value
from hedonfit.tools import TOOLS, HedonfitTools

# Wednesday
NOW = datetime(2026, 12, 16, 9, 0)


def booking_id(result: str) -> str:
    return result.rsplit("booking_id: ", 1)[1].strip()


class DeskTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.clock = NOW
        self.desk = Desk(MemoryStore(), StudioConfig(), now=lambda: self.clock)

    async def book(self, date="2026-12-18", time="12:00", phone="9876543210"):
        return await self.desk.book("Virat", phone, date, time, "wedding")

    async def test_taken_slot_offers_neighbours(self):
        self.assertIn("Booking success: true", await self.book())
        result = await self.desk.check_slots("2026-12-18", "12:00")
        self.assertIn("Available: false. 12:00 is already booked", result)
        self.assertIn("before: 11:00", result)
        self.assertIn("after: 13:00", result)
        self.assertIn("Booking success: false", await self.book(phone="9000000000"))

    async def test_closed_past_and_break(self):
        self.assertIn("closed on Sunday", await self.desk.check_slots("2026-12-20"))
        self.assertIn("already passed", await self.desk.check_slots("2026-12-15", "12:00"))
        self.assertIn("fixed times", await self.desk.check_slots("2026-12-18", "14:00"))
        self.assertIn("break from 14:00 to 15:00", await self.desk.check_slots("2026-12-17"))

    async def test_missing_client_details(self):
        self.assertIn("false", await self.desk.book("unknown", "9876543210", "2026-12-18", "12:00", "x"))
        self.assertIn("false", await self.desk.book("Virat", "0", "2026-12-18", "12:00", "x"))

    async def test_reminder_rules_and_due_call(self):
        bid = booking_id(await self.book(date="2026-12-16"))
        self.assertIn("earlier than the appointment", await self.desk.set_reminder(bid, "13:00"))
        self.assertIn("already passed", await self.desk.set_reminder(bid, "08:00"))
        self.assertIn("set at 10:00", await self.desk.set_reminder(bid, "none"))
        self.assertEqual(await self.desk.due_calls(), [])
        self.clock = NOW.replace(hour=10, minute=1)
        [(agent, row)] = await self.desk.due_calls()
        self.assertEqual(agent, "hedonfit_reminder")
        self.assertTrue(await self.desk.claim_call(agent, row))
        self.assertFalse(await self.desk.claim_call(agent, row))
        self.assertEqual(await self.desk.due_calls(), [])

    async def test_pending_confirmation(self):
        normal = booking_id(await self.desk.book_pending("Virat", "9876543210", "2026-12-17", "wedding"))
        await self.desk.book_pending("Ravi", "9000000000", "2026-12-17", "business", "40000")
        await self.desk.set_reminder(normal, "none")
        self.clock = datetime(2026, 12, 17, 10, 0)
        due = await self.desk.due_calls()
        self.assertEqual([(a, r["id"]) for a, r in due], [("hedonfit_confirm", normal)])
        result = await self.desk.confirm_time(normal, "17:00")
        self.assertIn("Success: true", result)
        self.assertIn("reminder call is set at", result)

    async def test_reschedule_and_cancel(self):
        bid = booking_id(await self.book())
        self.assertIn("true", await self.desk.reschedule(bid, "2026-12-19", "15:00"))
        self.assertIn("2026-12-19 at 15:00", await self.desk.find("+91 98765 43210"))
        self.assertIn("true", await self.desk.cancel(bid))
        self.assertIn("false", await self.desk.find("9876543210"))

    async def test_cannot_touch_another_number(self):
        bid = booking_id(await self.book(phone="9000000000"))
        tools = HedonfitTools(None, self.desk, "hedonfit_main", caller_phone="+919876543210")
        self.assertIn("No such appointment", await tools.cancel_appointment(bid))
        self.assertIn("No upcoming", await tools.find_my_appointments("9000000000"))


class SettingsTests(unittest.IsolatedAsyncioTestCase):
    async def test_dashboard_hours_reach_the_agent(self):
        store = MemoryStore()
        await set_value(store, "studio", StudioConfig(open="10:00", close="13:00", break_start="",
                                                      break_end="", days=[6]).to_dict())
        desk = await Desk.open(store, now=lambda: NOW)
        self.assertIn("from 10:00 to 13:00. Free", await desk.check_slots("2026-12-20"))
        self.assertIn("closed on Friday", await desk.check_slots("2026-12-18"))

    async def test_capacity(self):
        desk = Desk(MemoryStore(), StudioConfig(capacity=2), now=lambda: NOW)
        for phone in ("9000000001", "9000000002"):
            self.assertIn("true", await desk.book("A", phone, "2026-12-18", "12:00", "x"))
        self.assertIn("false", await desk.book("A", "9000000003", "2026-12-18", "12:00", "x"))

    async def test_missed_confirmation_is_retried_once(self):
        clock = [NOW]
        desk = Desk(MemoryStore(), StudioConfig(retry_minutes=30), now=lambda: clock[0])
        await desk.book_pending("A", "9000000001", "2026-12-17", "x")
        for hour, minute in ((10, 0), (10, 30)):
            clock[0] = datetime(2026, 12, 17, hour, minute)
            [(agent, row)] = await desk.due_calls()
            await desk.claim_call(agent, row)
            await desk.finish_call(agent, row["id"], answered=False)
        clock[0] = datetime(2026, 12, 17, 12, 0)
        self.assertEqual(await desk.due_calls(), [])


class ApiTests(unittest.TestCase):
    """The dashboard's requests, against in-memory storage."""

    def setUp(self):
        os.environ.update(HEDONFIT_STORE="memory", DASHBOARD_PASSWORD="pw")
        make_store().tables.clear()
        self.client = TestClient(app, headers={"X-Dashboard-Password": "pw"})

    def test_password_is_required(self):
        self.assertEqual(TestClient(app).get("/api/stats").status_code, 401)

    def test_booking_flow(self):
        day = now_ist() + timedelta(days=7)
        if day.weekday() == 6:
            day += timedelta(days=1)
        date = f"{day:%Y-%m-%d}"
        body = {"client_name": "Virat", "phone": "9876543210", "date": date, "time": "12:00", "occasion": "wedding"}
        self.assertEqual(self.client.post("/api/appointments", json=body).status_code, 200)
        clash = self.client.post("/api/appointments", json={**body, "phone": "9000000000"})
        self.assertIn("already booked", clash.json()["detail"])
        [row] = self.client.get("/api/appointments", params={"q": "vir"}).json()
        self.assertEqual(row["source"], "dashboard")
        url = f"/api/appointments/{row['id']}"
        self.assertEqual(self.client.patch(url + "/status", json={"status": "cancelled"}).status_code, 200)
        self.assertEqual(self.client.get("/api/stats").json()["cancelled"], 1)
        self.assertEqual(self.client.get("/api/contacts").json()[0]["name"], "Virat")

    def test_settings_are_checked_and_saved(self):
        settings = self.client.get("/api/settings").json()
        bad = self.client.put("/api/settings", json={**settings, "close": "09:00"})
        self.assertEqual(bad.status_code, 400)
        self.client.put("/api/settings", json={**settings, "open": "09:00"})
        self.assertEqual(self.client.get("/api/settings").json()["open"], "09:00")


class PromptAndToolTests(unittest.TestCase):
    def test_prompts_are_filled(self):
        for agent in FILES:
            instructions, greeting = load(agent, {"client_name": "Virat"})
            for text in (instructions, greeting):
                self.assertNotIn("{{", text)
                self.assertNotIn("@", text)

    def test_every_tool_builds(self):
        for agent in TOOLS:
            tools = HedonfitTools(None, Desk(MemoryStore(), StudioConfig()), agent)
            self.assertEqual(len(tools.build()), len(TOOLS[agent]))


if __name__ == "__main__":
    unittest.main()
