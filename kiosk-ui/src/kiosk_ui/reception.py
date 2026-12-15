"""The receptionist's state, as the receptionist service (voice-memory) wants it with every turn.

``context(...)`` is None while the receptionist is at the desk (nothing changes), and otherwise says why they are away,
when they are back, and who the programme coordinator is (name, office room, and whether an email address is set so
the coordinator can be told a visitor is coming).
"""

from __future__ import annotations

from datetime import date, datetime

from kiosk_ui.admin_store import AdminStore, CoordinatorEntry
from kiosk_ui.directory import FacultyDirectory


def main_coordinator(store: AdminStore) -> CoordinatorEntry | None:
    return store.state.coordinators[0] if store.state.coordinators else None


def coordinator_room(entry: CoordinatorEntry, directory: FacultyDirectory) -> str | None:
    """Their 8th-floor office: from the faculty sheet when linked to a person, else what the office typed."""
    if entry.faculty_id and (room := directory.rooms.get(entry.faculty_id)):
        return room
    return entry.room or None


def busy_now(store: AdminStore, directory: FacultyDirectory, faculty_id: str | None, now: datetime) -> dict | None:
    """Is this person likely to be busy right now? What the office has set comes first (on leave, in a meeting, out);
    then their timetable (a class, with back-to-back classes counted as one stretch). None: nothing says so."""
    if not faculty_id:
        return None
    s = store.state.faculty_status.get(faculty_id)
    if s is not None and s.active(now):
        until = None if s.until.date() != now.date() or (s.until.hour, s.until.minute) == (23, 59) else s.until.strftime("%H:%M")
        if s.state == "on_leave":
            return {"kind": "leave", "until": None}
        if s.state in ("meeting", "out") and until:
            return {"kind": s.state, "until": until}
        if s.state == "in":
            return None  # the office says they are in the cabin
    day, hhmm = now.strftime("%A"), now.strftime("%H:%M")
    rows = sorted((c for c in directory.classes.get(faculty_id, []) if c["day"] == day), key=lambda c: c["start"])
    end = None
    for c in rows:
        if end is None and c["start"] <= hhmm < c["end"]:
            end = c["end"]
        elif end is not None and c["start"] <= end < c["end"]:  # the next class starts as this one ends
            end = c["end"]
    return {"kind": "class", "until": end} if end else None


def away(store: AdminStore, today: date) -> bool:
    status = store.state.reception
    return status is not None and status.away(today)


def context(store: AdminStore, directory: FacultyDirectory, today: date, now: datetime | None = None) -> dict | None:
    status = store.state.reception
    if status is None or not status.away(today):
        return None
    out: dict = {"available": False, "reason": status.reason, "note": status.note,
                 "back": status.back_on().isoformat() if status.back_on() else None, "coordinator": None}
    entry = main_coordinator(store)
    if entry is not None:
        out["coordinator"] = {"name": entry.name, "room": coordinator_room(entry, directory), "programme": entry.programme,
                              "reachable": bool(entry.email),
                              "busy": busy_now(store, directory, entry.faculty_id, now or datetime.now())}
    return out


def away_text(ctx: dict) -> str:
    """The notice in English, for when the language service can't be reached (same wording as voice-memory's)."""
    out = ["The receptionist is on leave." if ctx.get("reason") == "leave" else "The receptionist is not available right now."]
    if ctx.get("back"):
        d = date.fromisoformat(ctx["back"])
        out.append(f"They will be back on {d.day:02d}-{d.month:02d}-{d.year}.")
    c = ctx.get("coordinator")
    if not c:
        out.append("Please wait here, or ask at the front desk.")
    elif c.get("room"):
        out.append(f"You can meet {c['name']}, the programme coordinator, in room {c['room']}.")
    else:
        out.append(f"You can meet {c['name']}, the programme coordinator.")
    b = (c or {}).get("busy")
    if b and b.get("kind") == "leave":
        out += [f"{c['name']} is on leave today.", "Please wait here, or ask at the front desk."]
    elif b and b.get("until"):
        h, m = (int(x) for x in b["until"].split(":"))
        what = {"class": "is in a class", "meeting": "is in a meeting", "out": "is out of the office"}.get(b["kind"], "is busy")
        out += [f"{c['name']} {what} until {h % 12 or 12}:{m:02d} {'am' if h < 12 else 'pm'}.",
                "Please wait a little, or come back after that."]
    return " ".join(out)
