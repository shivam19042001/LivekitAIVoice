"""Places the reminder and time-confirmation calls when they fall due."""

import logging
import os

from .desk import Desk
from .dispatch import dispatch
from .store import make_store

logger = logging.getLogger("hedonfit")


async def run_due_calls() -> None:
    if not os.getenv("OUTBOUND_TRUNK_ID"):
        logger.warning("Outbound calls are on but OUTBOUND_TRUNK_ID is not set")
        return
    desk = await Desk.open(make_store())
    for agent, row in await desk.due_calls():
        if not await desk.claim_call(agent, row):
            continue
        try:
            await dispatch({"agent": agent, "booking_id": row["id"], "phone_number": f"+91{row['phone']}"})
            logger.info("Dispatched %s for booking %s", agent, row["id"])
        except Exception as exc:
            logger.error("Dispatch failed for %s: %s", row["id"], exc)
            await desk.finish_call(agent, row["id"], answered=False)
