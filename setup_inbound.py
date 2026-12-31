"""One-time setup: route incoming Vobiz calls to the Hedonfit main agent.

Run `python setup_inbound.py`, then in the Vobiz dashboard point your number's inbound
calls at your LiveKit SIP URI (LiveKit Cloud -> Project settings).
"""

import asyncio
import json
import os

from dotenv import load_dotenv
from livekit import api

from hedonfit.dispatch import agent_name

load_dotenv(".env")

TRUNK_NAME = "Hedonfit Inbound"


async def main() -> None:
    number = os.getenv("HEDONFIT_INBOUND_NUMBER") or os.getenv("VOBIZ_OUTBOUND_NUMBER", "")
    if not number:
        raise SystemExit("Set HEDONFIT_INBOUND_NUMBER in .env")

    async with api.LiveKitAPI() as lk:
        existing = await lk.sip.list_inbound_trunk(api.ListSIPInboundTrunkRequest())
        for trunk in existing.items:
            if trunk.name == TRUNK_NAME or number in trunk.numbers:
                raise SystemExit(f"An inbound trunk already exists: {trunk.sip_trunk_id} ({trunk.name}). Nothing changed.")

        trunk = await lk.sip.create_inbound_trunk(api.CreateSIPInboundTrunkRequest(
            trunk=api.SIPInboundTrunkInfo(name=TRUNK_NAME, numbers=[number])))
        rule = await lk.sip.create_dispatch_rule(api.CreateSIPDispatchRuleRequest(
            name="Hedonfit incoming calls",
            trunk_ids=[trunk.sip_trunk_id],
            rule=api.SIPDispatchRule(
                dispatch_rule_individual=api.SIPDispatchRuleIndividual(room_prefix="hedonfit-in-")),
            room_config=api.RoomConfiguration(agents=[api.RoomAgentDispatch(
                agent_name=agent_name(), metadata=json.dumps({"agent": "hedonfit_main"}))]),
        ))
        print(f"Inbound trunk {trunk.sip_trunk_id} and dispatch rule {rule.sip_dispatch_rule_id} created for {number}")


if __name__ == "__main__":
    asyncio.run(main())
