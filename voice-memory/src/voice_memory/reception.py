"""When the receptionist is away: tell the visitor, and point them to the programme coordinator instead.

The department office sets this on the kiosk's admin dashboard (the receptionist is on leave until a date, or not
available for now; who the programme coordinator is and where they sit). The kiosk sends the current state with every
turn as a ``ReceptionContext``; this module turns it into the sentences the visitor hears.

The sentences are built from the same English wording as the hand-written phrases in ``i18n/phrases.py``, so a visitor
in Kannada gets the curated Kannada version of each, and an English visitor gets this text as it is.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field


class Busy(BaseModel):
    """Why the coordinator may not be free right now (from their timetable, or what the office has set)."""

    kind: str = Field(description="class | meeting | out | leave")
    until: str | None = Field(default=None, description="HH:MM today, when it ends")


class Coordinator(BaseModel):
    name: str = Field(min_length=1, max_length=100)  # "Dr Ravi Kumar"
    room: str | None = Field(default=None, max_length=12)  # their 8th-floor office, "874"; None: not on this floor
    programme: str | None = Field(default=None, max_length=80)
    reachable: bool = Field(default=False, description="An email address is set, so they can be told a visitor is coming.")
    busy: Busy | None = None


class ReceptionContext(BaseModel):
    available: bool = True
    reason: str = Field(default="unavailable", description="leave | unavailable")
    back: date | None = Field(default=None, description="The receptionist is back on this day.")
    note: str | None = Field(default=None, max_length=200)
    coordinator: Coordinator | None = None

    @property
    def away(self) -> bool:
        return not self.available


def fmt_date(d: date) -> str:
    """dd-mm-yyyy: the same in every language, and unambiguous."""
    return f"{d.day:02d}-{d.month:02d}-{d.year}"


def clock12(hhmm: str) -> str:
    """"13:45" -> "1:45 pm" (the form the translator layer recognises as a time of day)."""
    h, m = (int(x) for x in hhmm.split(":"))
    return f"{h % 12 or 12}:{m:02d} {'am' if h < 12 else 'pm'}"


def busy_sentences(c: Coordinator) -> list[str]:
    b = c.busy
    if b is None:
        return []
    if b.kind == "leave":
        return [f"{c.name} is on leave today.", "Please wait here, or ask at the front desk."]
    if not b.until:
        return []
    what = {"class": "is in a class", "meeting": "is in a meeting", "out": "is out of the office"}.get(b.kind)
    if what is None:
        return []
    return [f"{c.name} {what} until {clock12(b.until)}.", "Please wait a little, or come back after that."]


def away_sentences(ctx: ReceptionContext) -> list[str]:
    """Why the receptionist cannot help, and who can. Wording matches ``phrases.PHRASES`` exactly."""
    out = ["The receptionist is on leave." if ctx.reason == "leave" else "The receptionist is not available right now."]
    if ctx.back:
        out.append(f"They will be back on {fmt_date(ctx.back)}.")
    c = ctx.coordinator
    if c is None:
        out.append("Please wait here, or ask at the front desk.")
    elif c.room:
        out.append(f"You can meet {c.name}, the programme coordinator, in room {c.room}.")
    else:
        out.append(f"You can meet {c.name}, the programme coordinator.")
    if c is not None:
        out += busy_sentences(c)
    return out


def away_text(ctx: ReceptionContext) -> str:
    return " ".join(away_sentences(ctx))


def coordinator_told(ctx: ReceptionContext) -> str:
    c = ctx.coordinator
    return f"I've let {c.name} know you are coming." if c is not None else ""


def coordinator_room_id(ctx: ReceptionContext) -> str | None:
    c = ctx.coordinator
    return f"room:{c.room.casefold()}" if c is not None and c.room else None
