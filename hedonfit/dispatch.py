"""Starting calls through LiveKit."""

import json
import os
import uuid

from livekit import api as lk_api


def agent_name() -> str:
    return os.getenv("AGENT_NAME") or "outbound-caller"


def livekit_problem() -> str:
    missing = [k for k in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET") if not os.getenv(k)]
    return f"Missing in .env: {', '.join(missing)}" if missing else ""


async def dispatch(metadata: dict, room: str = "") -> str:
    """Ask the agent worker to join a room and run one call. Returns the room name."""
    room = room or f"{metadata['agent']}-{uuid.uuid4().hex[:8]}"
    async with lk_api.LiveKitAPI() as lk:
        await lk.agent_dispatch.create_dispatch(lk_api.CreateAgentDispatchRequest(
            agent_name=agent_name(), room=room, metadata=json.dumps(metadata)))
    return room


async def browser_call(metadata: dict) -> dict:
    """A test call from the browser: no phone network involved."""
    room = await dispatch({**metadata, "browser": True})
    token = (lk_api.AccessToken()
             .with_identity(f"browser_{uuid.uuid4().hex[:6]}")
             .with_grants(lk_api.VideoGrants(room_join=True, room=room))
             .to_jwt())
    return {"url": os.environ["LIVEKIT_URL"], "token": token, "room": room}
