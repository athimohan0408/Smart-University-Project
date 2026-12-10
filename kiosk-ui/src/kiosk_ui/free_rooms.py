"""Free classrooms: "Is there an empty classroom for group study?" -> the rooms no class is timetabled in, and until when.

Worked out from the class timetable, never from the room itself:
- **Rooms**: the faculty workbook's "Rooms" sheet (classrooms and labs on this floor, each class's own classroom:
  808 = 5 MCA A, 814 = 2 MSc AIML ...). The admin dashboard's timetable upload keeps it current.
- **Sessions**: every timetable line in rag-core's ``faculty.json`` ("9.45 to 11.45 am - 2 MCA A DSA LAB"), with
  its programme, semester and section.

A room counts as **in use** whenever a class that may be in it has a session, which errs towards "busy":
- a class's session uses its own classroom (a session with no section, "5 MCA ...", uses every section's room);
- a lab session also uses the lab (the class may be there or in its room, the timetable doesn't say);
- an elective with a room of its own (``data/students.yaml``: ADA in the MCA Lab) uses that room instead;
- a room the office closed (admin dashboard) is never free;
- a room the office opened for use (admin dashboard: a class cancelled, a room kept for a group) is free while it is
  open, even when the timetable has a class in it. An opening is for anyone, students or teachers: a student (or a
  visitor, by default) is offered only openings for anyone or for students, a teacher those for anyone or teachers;
- a room a faculty member booked on the faculty dashboard is busy while booked, and a room is free only until its
  next booking.
Classes taught by staff who aren't on the faculty sheet don't appear in the timetable, so every answer says to check at
the door. Outside class hours nothing is claimed.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
DAY_START, DAY_END = "07:30", "17:00"  # class hours (rag-core's kb.day_start / kb.day_end)
_PROGRAMME = {"msc aiml": "MSAIM", "msaim": "MSAIM", "mca": "MCA", "bca": "BCA", "bsc": "BSC"}
CHECK = "A room can still be in use for something that isn't on the timetable, so please check at the door."

# "free / empty / available classroom", "a room for group study", "can we use room 812"
_FREE = re.compile(r"\b(free|empty|vacant|available|unoccupied|unused|idle)\b", re.IGNORECASE)
_ROOMISH = re.compile(r"\b(rooms?|class\s?rooms?|classes|labs?|space|spot)\b", re.IGNORECASE)
_STUDY = re.compile(r"\bgroup[- ]stud(y|ies)\b|\b(place|room|somewhere|space) to (study|sit|work|discuss)\b|"
                    r"\bstudy (room|space)\b|\bcan (we|i) use\b|\bno class (in|going on)\b|"
                    r"\b(need|want|require|book)\s+(a|an|one)\s+((empty|free|spare)\s+)?(class\s?room|room|lab)\b|"
                    r"\broom for (an? )?(extra|special|remedial) class\b", re.IGNORECASE)
_TEACHER = re.compile(r"\b(teachers?|faculty|professors?|lecturers?|staff|sir|ma'?am|madam|extra class|special class|"
                      r"remedial class|to teach|take (a|my) class)\b", re.IGNORECASE)
_TIME = re.compile(r"\b(?:at|by|around|from)\s+(\d{1,2})(?::|\.)?(\d{2})?\s*(am|pm|a\.m\.|p\.m\.)?", re.IGNORECASE)
_ROOM_NO = re.compile(r"\b(8\d\d)\b")


def asks_free_room(text: str) -> bool:
    return bool((_FREE.search(text) and _ROOMISH.search(text)) or _STUDY.search(text))


def _hm(value: str) -> str:
    h, _, m = value.strip().replace(".", ":").partition(":")
    return f"{int(h):02d}:{int(m or 0):02d}"


def _spoken(hhmm: str) -> str:
    """'13:45' -> '1:45 pm', '09:00' -> '9 am'."""
    h, m = int(hhmm[:2]), int(hhmm[3:])
    suffix = "am" if h < 12 else "pm"
    h12 = h % 12 or 12
    return f"{h12}{':%02d' % m if m else ''} {suffix}"


@dataclass(frozen=True)
class Room:
    number: str  # "808"
    name: str  # "MCA classroom, semester 5, section A"
    lab: bool
    programme: str | None  # "MCA", "MSAIM"
    semester: int | None
    section: str | None

    @property
    def id(self) -> str:
        return f"room:{self.number.casefold()}"


@dataclass(frozen=True)
class Session:
    day: str
    start: str
    end: str
    programme: str
    semester: int | None
    section: str | None
    code: str
    lab: bool

    @property
    def label(self) -> str:
        return " ".join(str(x) for x in (self.semester, "MSc AIML" if self.programme == "MSAIM" else self.programme,
                                          self.section) if x)


@dataclass
class Answer:
    text: str
    room_id: str | None = None


@dataclass
class RoomBook:
    rooms: list[Room] = field(default_factory=list)
    sessions: list[Session] = field(default_factory=list)
    elective_rooms: dict[tuple[str, int | None], dict[str, str]] = field(default_factory=dict)

    @classmethod
    def load(cls, workbook: Path, faculty_json: Path, students=None) -> RoomBook:
        book = cls()
        book.rooms = _read_rooms(workbook)
        if faculty_json.exists():
            seen = set()
            for fac in json.loads(faculty_json.read_text(encoding="utf-8")).get("faculty", []):
                for t in fac.get("timetable") or []:
                    if not (t.get("day") and t.get("start_time") and t.get("end_time") and t.get("programme")):
                        continue
                    s = Session(t["day"], _hm(t["start_time"]), _hm(t["end_time"]), str(t["programme"]).upper(),
                                t.get("semester"), t.get("section"), str(t.get("subject_code") or ""), bool(t.get("is_lab")))
                    if s not in seen:
                        seen.add(s)
                        book.sessions.append(s)
        for sc in getattr(students, "classes", {}).values():  # electives with a room of their own
            sem, _, prog = sc.label.partition(" ")
            book.elective_rooms[(prog.upper(), int(sem) if sem.isdigit() else None)] = {
                c: r for c, r in sc.rooms.items() if c in sc.electives}
        return book

    # ---- who uses which room when ----------------------------------------------------------------------------

    def rooms_of(self, s: Session) -> list[Room]:
        own = self.elective_rooms.get((s.programme, s.semester), {})
        if s.code in own:
            return [r for r in self.rooms if r.number == own[s.code]]
        home = [r for r in self.rooms if not r.lab and r.programme == s.programme and r.semester == s.semester
                and (r.section is None or s.section is None or r.section == s.section)]
        if not home:
            return []  # a class whose classroom isn't on this floor
        return home + ([r for r in self.rooms if r.lab] if s.lab else [])

    def day_sessions(self, room: Room, day: str) -> list[tuple[str, str, str]]:
        """(start, end, who) of the timetabled classes in a room that weekday, merged when back to back with the same
        class: the faculty dashboard's timeline."""
        out: list[tuple[str, str, str]] = []
        for s in sorted((s for s in self.sessions if s.day == day and room in self.rooms_of(s)), key=lambda s: s.start):
            who = f"{s.label} {s.code}".strip()
            if out and out[-1][2] == who and out[-1][1] >= s.start:
                out[-1] = (out[-1][0], max(out[-1][1], s.end), who)
            else:
                out.append((s.start, s.end, who))
        return out

    def using(self, room: Room, day: str, hhmm: str) -> list[Session]:
        return [s for s in self.sessions if s.day == day and s.start <= hhmm < s.end and room in self.rooms_of(s)]

    def free_until(self, room: Room, day: str, hhmm: str) -> str:
        """When the room's next timetabled session starts today (or the end of class hours)."""
        starts = [s.start for s in self.sessions if s.day == day and s.start > hhmm and room in self.rooms_of(s)]
        return min(starts, default=DAY_END)

    def busy_until(self, room: Room, day: str, hhmm: str) -> str:
        """When the room is next free, following back-to-back sessions."""
        t = hhmm
        while (now := self.using(room, day, t)):
            t = max(s.end for s in now)
        return t

    # ---- the answer ------------------------------------------------------------------------------------------

    def answer(self, question: str, now: datetime, room_name=lambda r: f"room {r.number}",
               distance=lambda r: 0.0, closed=lambda r: None, opened=lambda r, day, hhmm: None,
               booked=lambda r, day: []) -> Answer | None:
        """closed(room) -> the office's closure or None; opened(room, date, 'HH:MM') -> the office's opening or None;
        booked(room, date) -> the faculty bookings that day (start, end, by_name, purpose)."""
        if not self.rooms:
            return None
        on, hhmm, when = _when(question, now)
        day = DAYS[on.weekday()]
        asker = "teachers" if _TEACHER.search(question) else "students"

        def opening(r):
            o = opened(r, on, hhmm)
            return o if o is not None and o.audience in ("anyone", asker) else None

        def booking_now(r):
            return next((b for b in booked(r, on) if b.start <= hhmm < b.end), None)

        def until_booked(r, until: str) -> str:  # free only until the room's next booking
            return min([until, *(b.start for b in booked(r, on) if b.start > hhmm)])

        others = [(r, o) for r in self.rooms if closed(r) is None and (o := opened(r, on, hhmm)) is not None
                  and o.audience not in ("anyone", asker)]  # opened, but for the other group
        if day == "Sunday" or not (DAY_START <= hhmm < DAY_END):  # no timetable then; only what the office opened
            office = [(r, o) for r in self.rooms if closed(r) is None and (o := opening(r)) is not None]
            if office:
                r, o = min(office, key=lambda ro: distance(ro[0]))
                names = _join_names([room_name(x) for x, _ in office])
                note = f" ({o.note})" if o.note else ""
                return Answer(f"The department office has made {names} available {when}{note}; "
                              f"{room_name(r)} is open until {_spoken(o.end)}. I've shown you the way.", room_id=r.id)
        if day == "Sunday":
            first = ("Today is" if on == now.date() else "Tomorrow is" if when.startswith("tomorrow") else "That is")
            return Answer(f"{first} a Sunday, when there are no "
                          "classes, so I can't say whether the classrooms are open. Please ask at the desk.")
        if not (DAY_START <= hhmm < DAY_END):
            return Answer(f"Classes run from {_spoken(DAY_START)} to {_spoken(DAY_END)}, Monday to Saturday. "
                          f"Outside those hours I can't say whether the classrooms are open; please ask at the desk.")
        asked = [r for r in self.rooms if any(m == r.number for m in _ROOM_NO.findall(question))]
        if not asked and re.search(r"\blab\b", question, re.IGNORECASE) and not re.search(r"\b(free|empty)\s+(class|room)", question, re.IGNORECASE):
            asked = [r for r in self.rooms if r.lab]
        if asked:
            r = asked[0]
            if closed(r) is None and (b := booking_now(r)) is not None:
                why = f" ({b.purpose})" if b.purpose else ""
                return Answer(f"No, {b.by_name} has booked {room_name(r)} {when}, until {_spoken(b.end)}{why}. Ask me for "
                              "a free classroom and I'll find another.", room_id=r.id)
            found = self._one(r, day, hhmm, when, room_name, closed, opened(r, on, hhmm), asker)
            nxt = until_booked(r, DAY_END)
            if found.text.startswith("Yes") and nxt < DAY_END:
                found.text = found.text.replace(" " + CHECK, "") + (f" Note: it is booked from {_spoken(nxt)}. " + CHECK)
            return found
        if numbers := _ROOM_NO.findall(question):  # a room that isn't a classroom (a cabin, the placement office)
            known = ", ".join(r.number for r in self.rooms)
            return Answer(f"Room {numbers[0]} isn't a classroom, so I can't tell from the timetable. "
                          f"I can check the classrooms and the lab: {known}.")
        free = [r for r in self.rooms if closed(r) is None and booking_now(r) is None
                and (opening(r) or not self.using(r, day, hhmm))]
        also = "".join(f" The department office has also opened {room_name(r)} for {o.audience} until "
                       f"{_spoken(o.end)}." for r, o in others)
        if not free:
            open_rooms = [r for r in self.rooms if closed(r) is None]
            some_closed = len(open_rooms) < len(self.rooms)
            some_booked = any(booking_now(r) for r in open_rooms)
            head = (f"By the timetable, every classroom on this floor has a class {when}"
                    + (" or is closed" if some_closed else "") + (" or is booked by a faculty member" if some_booked else "")
                    + ".")
            if not open_rooms:
                return Answer(head + also + " Please ask at the desk.")
            soonest = min(open_rooms, key=lambda r: (self.busy_until(r, day, hhmm), distance(r)))
            until = self.busy_until(soonest, day, hhmm)
            if until >= DAY_END:
                return Answer(head + " None is free again before classes end." + also + " Please ask at the desk.")
            return Answer(f"{head} The first to be free is {room_name(soonest)}, from {_spoken(until)}.{also} " + CHECK)
        free.sort(key=lambda r: (distance(r), r.number))
        groups: dict[str, list[Room]] = {}  # until when -> rooms, nearest first
        parts = []
        for r in free:
            if (o := opening(r)) is not None:  # the office's word, said as such
                until = until_booked(r, o.end if self.using(r, day, hhmm) else max(o.end, self.free_until(r, day, hhmm)))
                note = f" ({o.note})" if o.note else ""
                parts.append(f"{room_name(r)} is open until {_spoken(until)}: the department office has made it "
                             f"available{'' if o.audience == 'anyone' else ' for ' + o.audience}{note}")
            else:
                groups.setdefault(until_booked(r, self.free_until(r, day, hhmm)), []).append(r)
        for until, rooms in groups.items():
            names = [room_name(r) for r in rooms]
            names = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
            span = f"until classes end at {_spoken(DAY_END)}" if until == DAY_END else f"until {_spoken(until)}"
            parts.append(f"{names} {'is' if len(rooms) == 1 else 'are'} free {span}")
        listing = parts[0] if len(parts) == 1 else "; ".join(parts[:-1]) + "; and " + parts[-1]
        source = "By the timetable, " if groups else ""
        when_said = when if source else when[0].upper() + when[1:]
        nearest = (f" The nearest is {room_name(free[0])}; I've shown you the way." if len(free) > 1
                   else " I've shown you the way.")
        use = "to teach" if asker == "teachers" else "for group study"
        text = (f"{source}{when_said}: {listing}. You can use "
                f"{'it' if len(free) == 1 else 'any of these'} {use}.{nearest}{also} " + CHECK)
        return Answer(text, room_id=free[0].id)

    def _one(self, r: Room, day, hhmm, when, room_name, closed, o, asker) -> Answer:
        if (c := closed(r)) is not None:
            return Answer(f"{room_name(r).capitalize()} is closed: {c.reason}. Please ask at the desk for another room.")
        if o is not None:
            using = self.using(r, day, hhmm)
            until = o.end if using else max(o.end, self.free_until(r, day, hhmm))
            note = f" Note from the office: {o.note}." if o.note else ""
            if o.audience in ("anyone", asker):
                who = "" if o.audience == "anyone" else f" for {o.audience}"
                return Answer(f"Yes, the department office has made {room_name(r)} available{who} {when}, until "
                              f"{_spoken(until)}, so you can use it.{note}", room_id=r.id)
            return Answer(f"The department office has opened {room_name(r)} {when} for {o.audience} only, until "
                          f"{_spoken(until)}.{note} Ask me for a free classroom and I'll find another.", room_id=r.id)
        using = self.using(r, day, hhmm)
        if using:
            who = " and ".join(dict.fromkeys(s.label for s in using))
            return Answer(f"No, by the timetable {room_name(r)} has {who}'s class {when}, until "
                          f"{_spoken(self.busy_until(r, day, hhmm))}. Ask me for a free classroom and I'll find another.",
                          room_id=r.id)
        until = self.free_until(r, day, hhmm)
        span = "for the rest of the day" if until == DAY_END else f"until {_spoken(until)}"
        return Answer(f"Yes, by the timetable {room_name(r)} is free {when}, {span}, so you can use it. " + CHECK,
                      room_id=r.id)


def _join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _when(question: str, now: datetime) -> tuple[date, str, str]:
    """(date, 'HH:MM', how to say it) asked about: now, "at 2 pm", "tomorrow at 10", "on Monday at 11:45" (the next
    Monday)."""
    q = question.casefold()
    day = now.date()
    day_words = ""
    if "tomorrow" in q:
        day, day_words = day + timedelta(days=1), "tomorrow"
    else:
        for i, d in enumerate(DAYS):
            if re.search(rf"\b{d.casefold()}\b", q) and i != now.weekday():
                day, day_words = day + timedelta(days=(i - now.weekday()) % 7), f"on {d}"
    if m := _TIME.search(question):
        h, mm, ampm = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").replace(".", "").casefold()
        if ampm == "pm" and h < 12:
            h += 12
        elif ampm == "am" and h == 12:
            h = 0
        elif not ampm and 1 <= h <= 6:  # "at 2" during class hours is the afternoon
            h += 12
        hhmm = f"{h:02d}:{mm:02d}"
        return day, hhmm, f"{day_words + ' ' if day_words else ''}at {_spoken(hhmm)}"
    if day_words:  # "tomorrow" with no time: from the start of the day
        return day, DAY_START, f"{day_words} at {_spoken(DAY_START)}"
    return day, now.strftime("%H:%M"), "right now"


def _read_rooms(workbook: Path) -> list[Room]:
    if not workbook.exists():
        return []
    import openpyxl

    wb = openpyxl.load_workbook(workbook, read_only=True, data_only=True)
    if "Rooms" not in wb.sheetnames:
        return []
    rows = list(wb["Rooms"].iter_rows(values_only=True))
    if not rows:
        return []
    head = [str(h or "").strip().casefold() for h in rows[0]]
    col = {name: head.index(name) for name in ("room no", "room name", "type", "programme", "semester", "section")
           if name in head}
    out = []
    for row in rows[1:]:
        get = lambda k: row[col[k]] if k in col and col[k] < len(row) else None  # noqa: E731
        kind = str(get("type") or "").strip().casefold()
        if get("room no") is None or kind not in ("classroom", "laboratory"):
            continue
        number = str(int(get("room no")) if isinstance(get("room no"), float) else get("room no")).strip()
        prog = str(get("programme") or "").strip()
        sem = get("semester")
        out.append(Room(number=number, name=str(get("room name") or "").strip(), lab=kind == "laboratory",
                        programme=_PROGRAMME.get(prog.casefold(), prog.upper() or None),
                        semester=int(sem) if isinstance(sem, (int, float)) else None,
                        section=str(get("section")).strip() if get("section") else None))
    return out
