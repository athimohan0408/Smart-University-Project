"""Students the kiosk can find: "Where is Riya Menon?" -> the room their class is in right now, by the timetable.

The roster (``data/students.yaml``: names, register numbers, electives) says who is in which class. When a class
meets comes from the faculty timetable (rag-core's ``faculty.json``, which the admin dashboard keeps current): every
session whose line reads "<timetable_label> <CODE>[ LAB]" ("9.45 to 11.45 am - 5 MSAIM SP LAB"). An elective
session counts only for the students who take that elective; it is held in the elective's room, every other
session in the class's own classroom.

It never claims where a student actually is, only where the timetable puts their class. No contact details.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import yaml

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_REG = re.compile(r"\b(\d{7})\b")
# words that are names in the roster but also everyday words: never enough on their own ("I want to meet ...")
_COMMON = {"meet", "joy", "victor", "ram"}
# "my name is Diya", "I'm Arjun": the visitor's own name, not someone they are looking for
_OWN_NAME = re.compile(r"\b(?:my\s+name\s+is|this\s+is|i\s+am|i'm|im)\s+(?!looking|searching|trying|here|a\b|an\b|the\b)"
                       r"((?:[a-z]+\s*){1,4})", re.IGNORECASE)
_ASKING_WHERE = re.compile(r"\b(where|which\s+(?:class|room|lab)|find|locate|meet|see|looking\s+for|search|seated|"
                           r"sitting|class(?:room)?|room|student)\b", re.IGNORECASE)
_STUDENT = re.compile(r"\bstudents?\b", re.IGNORECASE)
_TITLES = {"dr", "prof", "professor", "fr", "father", "sir", "mr", "ms", "mrs", "miss", "madam", "maam", "mam",
           "teacher", "faculty", "hod", "dean"}
# words that may stand next to a name in a question; any other word there could be the rest of someone else's
# name ("where is Dr Ashwini Patil?" is not student Rohan Patil)
_AROUND = {"where", "is", "the", "a", "an", "student", "students", "find", "can", "could", "i", "we", "you", "locate",
           "meet", "see", "looking", "look", "search", "searching", "for", "class", "classroom", "room", "lab", "which",
           "in", "sitting", "seated", "please", "to", "want", "need", "of", "msc", "aiml", "from", "my", "our", "friend",
           "sister", "brother", "son", "daughter", "cousin", "who", "does", "do", "how", "get", "now", "right", "today",
           "at", "his", "her", "their", "called", "named", "name", "whose", "s", "and", "or", "with", "tell", "me",
           "show", "go", "reach", "way", "currently", "be", "should", "would", "will", "has", "have", "about"}


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.casefold())


def _alone(word: str, seq: list[str], own: set[str]) -> bool:
    """One word of a student's name, said on its own: no title before it and no other name-like word beside it."""
    for i, w in enumerate(seq):
        if w != word:
            continue
        before, after = seq[i - 1] if i else "", seq[i + 1] if i + 1 < len(seq) else ""
        if before in _TITLES:
            return False
        if any(n and n not in own and n not in _AROUND and n.isalpha() for n in (before, after)):
            return False
        return True
    return False


def _hm(value: str) -> str:
    h, _, m = value.strip().replace(".", ":").partition(":")
    return f"{int(h):02d}:{int(m or 0):02d}"


@dataclass(frozen=True)
class Session:
    day: str
    start: str  # "09:45"
    end: str
    code: str  # "SP"
    lab: bool


@dataclass
class Student:
    reg: str
    name: str
    class_id: str
    electives: list[str]
    names: list[str]  # name and aliases, as written


@dataclass
class SchoolClass:
    id: str
    name: str  # "5th semester MSc AIML"
    label: str  # "5 MSAIM", as the timetable writes it
    classroom: str  # "815"
    subjects: dict[str, str]
    electives: set[str]
    rooms: dict[str, str]  # elective code -> room
    sessions: list[Session] = field(default_factory=list)

    def room_for(self, code: str) -> str:
        return self.rooms.get(code, self.classroom)


@dataclass
class Answer:
    text: str
    room_id: str | None = None  # "room:815": a route to draw
    options: list[str] = field(default_factory=list)  # "which one?" buttons
    outcome: str = "answered"


@dataclass
class StudentBook:
    classes: dict[str, SchoolClass] = field(default_factory=dict)
    students: list[Student] = field(default_factory=list)

    @classmethod
    def load(cls, roster: Path, faculty_json: Path) -> StudentBook:
        book = cls()
        if not roster.exists():
            return book
        raw = yaml.safe_load(roster.read_text(encoding="utf-8")) or {}
        for c in raw.get("classes") or []:
            sc = SchoolClass(id=c["id"], name=c["name"], label=c["timetable_label"], classroom=str(c["classroom"]),
                             subjects=dict(c.get("subjects") or {}), electives=set(c.get("electives") or []),
                             rooms={k: str(v) for k, v in (c.get("rooms") or {}).items()})
            book.classes[sc.id] = sc
            for s in c.get("students") or []:
                book.students.append(Student(reg=str(s["reg"]), name=s["name"], class_id=sc.id,
                                             electives=list(s.get("electives") or []),
                                             names=[s["name"], *(s.get("aliases") or [])]))
        book._read_timetable(faculty_json)
        return book

    def _read_timetable(self, faculty_json: Path) -> None:
        if not faculty_json.exists():
            return
        faculty = json.loads(faculty_json.read_text(encoding="utf-8")).get("faculty", [])
        for sc in self.classes.values():
            pattern = re.compile(rf"(?<![\w]){re.escape(sc.label)}\s+([A-Z]+)(\s+LAB)?\b", re.IGNORECASE)
            found: set[Session] = set()
            for fac in faculty:
                for t in fac.get("timetable") or []:
                    if not (t.get("day") and t.get("start_time") and t.get("end_time")):
                        continue
                    if m := pattern.search(t.get("raw") or ""):
                        found.add(Session(t["day"], _hm(t["start_time"]), _hm(t["end_time"]), m.group(1).upper(),
                                          bool(m.group(2))))
            sc.sessions = sorted(found, key=lambda s: (DAYS.index(s.day) if s.day in DAYS else 9, s.start, s.code))

    # ---- who is the visitor asking about? -------------------------------------------------------------------

    def match(self, text: str, faculty_names: list[str] = ()) -> tuple[list[Student], bool]:
        """Students the question names: by register number, by two or more words of a name, or by one word that only
        a student's name has (not a teacher's: "Varghese" could be Dr Nisha Varghese). Best matches only, and whether
        the match is a strong one (a register number or two words of a name)."""
        if regs := set(_REG.findall(text)):
            return [s for s in self.students if s.reg in regs], True
        text = _OWN_NAME.sub(" ", text)
        seq = _tokens(text)
        words = set(seq)
        teacher_words = {w for n in faculty_names for w in _tokens(n)}
        says_student = bool(_STUDENT.search(text))
        best, out = 0, []
        for s in self.students:
            score = 0
            for name in s.names:
                toks = {w for w in _tokens(name) if len(w) >= 2}
                hits = toks & words
                if len(hits) >= 2:
                    score = max(score, len(hits) + 1)  # two words of the name: that's who they mean
                elif len(hits) == 1:
                    (w,) = hits
                    if (len(w) >= 3 and w not in _COMMON and (says_student or w not in teacher_words)
                            and _alone(w, seq, set(_tokens(name)))):
                        score = max(score, 1)
            if score > best:
                best, out = score, [s]
            elif score and score == best:
                out.append(s)
        return out, best >= 3

    # ---- where is their class? -------------------------------------------------------------------------------

    def sessions_for(self, s: Student) -> list[Session]:
        sc = self.classes[s.class_id]
        return [x for x in sc.sessions if x.code not in sc.electives or x.code in s.electives]

    def now_and_next(self, s: Student, now: datetime) -> tuple[list[Session], tuple[int, Session] | None]:
        day, hhmm = DAYS[now.weekday()], now.strftime("%H:%M")
        mine = self.sessions_for(s)
        current = [x for x in mine if x.day == day and x.start <= hhmm < x.end]
        nxt = None
        for x in mine:
            if x.day not in DAYS:
                continue
            ahead = (DAYS.index(x.day) - now.weekday()) % 7
            if ahead == 0 and x.start <= hhmm:
                ahead = 7
            if nxt is None or (ahead, x.start) < (nxt[0], nxt[1].start):
                nxt = (ahead, x)
        return current, nxt

    def answer(self, text: str, now: datetime, faculty_names: list[str] = (),
               room_name=lambda r: f"room {r}") -> Answer | None:
        """The kiosk's answer to a question about a student, or None when the question names no student."""
        found, strong = self.match(text, faculty_names)
        if not found or not (strong or _ASKING_WHERE.search(text)):
            return None
        if len(found) > 1:
            if len(found) <= 4:
                names = [s.name for s in found]
                return Answer(f"I have more than one student by that name: {', '.join(names[:-1])} and {names[-1]}. "
                              "Which one do you mean?", outcome="clarification",
                              options=[f"Where is {n}?" for n in names])
            return Answer("Several students have that name. Please tell me the student's full name or register number.",
                          outcome="clarification")
        s = found[0]
        sc = self.classes[s.class_id]
        current, nxt = self.now_and_next(s, now)
        who = f"{s.name} is a {sc.name} student."
        if current:
            # one name per subject: "ADA" and "ADA LAB" at the same time is one session
            codes = {x.code: all(y.lab for y in current if y.code == x.code) for x in current}
            subjects = " and ".join(self._what(sc, Session(now.strftime("%A"), "", "", c, lab)) for c, lab in codes.items())
            room = sc.room_for(current[0].code)
            until = max(x.end for x in current)
            return Answer(f"{who} By the timetable, the class right now is {subjects}, until {until}, in "
                          f"{room_name(room)}. I've shown you the way on the map.", room_id=f"room:{room.casefold()}")
        text = f"{who} The timetable has no class for them right now, so I can't say exactly where they are."
        if nxt is not None:
            ahead, x = nxt
            when = "today" if ahead == 0 else "tomorrow" if ahead == 1 else f"on {x.day}"
            room = sc.room_for(x.code)
            text += (f" Their next class is {self._what(sc, x)} {when} at {x.start}, in {room_name(room)}. "
                     "I've shown you the way there on the map.")
            return Answer(text, room_id=f"room:{room.casefold()}")
        text += f" Their classroom is {room_name(sc.classroom)}. I've shown you the way there on the map."
        return Answer(text, room_id=f"room:{sc.classroom.casefold()}")

    @staticmethod
    def _what(sc: SchoolClass, x: Session) -> str:
        name = sc.subjects.get(x.code, x.code)
        return f"the {name} lab" if x.lab else name

