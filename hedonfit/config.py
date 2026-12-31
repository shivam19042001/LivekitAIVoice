"""Studio settings. The team edits them on the dashboard's Studio Settings tab.

The defaults below apply only until something is saved there. They are PLACEHOLDERS,
not Hedonfit's real timings.
"""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def now_ist() -> datetime:
    return datetime.now(IST).replace(tzinfo=None)


def to_minutes(hhmm: str) -> int:
    t = datetime.strptime(str(hhmm).strip(), "%H:%M")
    return t.hour * 60 + t.minute


def to_hhmm(minutes: int) -> str:
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


@dataclass
class StudioConfig:
    open: str = "11:00"
    close: str = "20:00"
    slot_minutes: int = 60
    capacity: int = 1
    break_start: str = "14:00"  # both empty = no break
    break_end: str = "15:00"
    days: list = field(default_factory=lambda: [0, 1, 2, 3, 4, 5])  # 0 = Monday
    pending_call_time: str = "10:00"
    reminder_time: str = "10:00"
    retry_minutes: int = 60

    @classmethod
    def from_dict(cls, data: dict) -> "StudioConfig":
        known = {k: v for k, v in (data or {}).items() if k in cls.__dataclass_fields__ and v is not None}
        return cls(**known)

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> str:
        """Problem with these settings in words, or ''."""
        try:
            opening, closing = to_minutes(self.open), to_minutes(self.close)
            to_minutes(self.pending_call_time)
            to_minutes(self.reminder_time)
            brk = None
            if self.break_start or self.break_end:
                brk = (to_minutes(self.break_start), to_minutes(self.break_end))
        except ValueError:
            return "Times must be filled in as HH:MM (both break times, or neither)."
        if opening >= closing:
            return "The studio must close after it opens."
        if brk and brk[0] >= brk[1]:
            return "The break must end after it starts."
        if self.slot_minutes < 15:
            return "Slot length must be 15 minutes or more."
        if self.capacity < 1:
            return "Clients per time slot must be at least 1."
        if not 1 <= self.retry_minutes <= 720:
            return "Retry must be between 1 and 720 minutes."
        if not self.days or any(d not in range(7) for d in self.days):
            return "Tick at least one open day."
        if not self.slots():
            return "These timings leave no appointment slot."
        return ""

    def slots(self) -> list:
        """Fixed appointment start times as HH:MM, skipping the break."""
        start, close = to_minutes(self.open), to_minutes(self.close)
        brk = (to_minutes(self.break_start), to_minutes(self.break_end)) if self.break_start else None
        out = []
        while start + self.slot_minutes <= close:
            if not (brk and start < brk[1] and start + self.slot_minutes > brk[0]):
                out.append(to_hhmm(start))
            start += self.slot_minutes
        return out
