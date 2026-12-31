"""Loads the three prompts (copied word for word from the Hedonfit handbook file)."""

import re
from pathlib import Path

from .config import now_ist

PROMPT_DIR = Path(__file__).parent / "prompts"

FILES = {"hedonfit_main": "main", "hedonfit_reminder": "reminder", "hedonfit_confirm": "confirm"}

PLATFORM_NOTES = """

PHONE SYSTEM NOTES
The tools named above are your functions: use them by those names.
You have one more tool, end_call. After you have said the closing line, or left a voicemail message, use end_call to hang up. Never mention it.
"""


def _fill(text: str, variables: dict) -> str:
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: str(variables.get(m.group(1)) or "unknown"), text)
    return re.sub(r"@(?=[a-z_]+\b)", "", text)


def load(agent: str, variables: dict) -> tuple:
    """Return (instructions, greeting) for one of the three agents."""
    name = FILES[agent]
    instructions = (PROMPT_DIR / f"{name}.txt").read_text(encoding="utf-8")
    greeting = (PROMPT_DIR / f"{name}_greeting.txt").read_text(encoding="utf-8").strip()
    hour = now_ist().hour
    part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    greeting = greeting.replace("Good morning/afternoon", f"Good {part}")
    return _fill(instructions, variables) + PLATFORM_NOTES, _fill(greeting, variables)
