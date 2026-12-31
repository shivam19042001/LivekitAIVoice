"""Records a call to a file and keeps it in a private Supabase Storage bucket."""

import logging
import os
import tempfile
from pathlib import Path

from livekit.agents.voice.recorder_io import RecorderIO

logger = logging.getLogger("hedonfit")

BUCKET = "hedonfit-recordings"


async def start(session, name: str):
    try:
        recorder = RecorderIO(agent_session=session)
        session.input.audio = recorder.record_input(session.input.audio)
        session.output.audio = recorder.record_output(session.output.audio)
        await recorder.start(output_path=Path(tempfile.gettempdir()) / f"{name}.ogg")
        return recorder
    except Exception as exc:
        logger.warning("Recording not started: %s", exc)
        return None


async def save(recorder):
    """Stop, upload, and return the stored path (or None)."""
    if not recorder:
        return None
    try:
        await recorder.aclose()
        path = recorder.output_path
        if os.getenv("HEDONFIT_STORE") == "memory":
            return str(path)
        from db import _adb
        bucket = (await _adb()).storage.from_(BUCKET)
        await bucket.upload(path.name, path.read_bytes(), {"content-type": "audio/ogg"})
        path.unlink()
        return path.name
    except Exception as exc:
        logger.warning("Recording not saved: %s", exc)
        return None


async def read(stored: str) -> bytes:
    if os.getenv("HEDONFIT_STORE") == "memory":
        return Path(stored).read_bytes()
    from db import _adb
    return await (await _adb()).storage.from_(BUCKET).download(stored)
