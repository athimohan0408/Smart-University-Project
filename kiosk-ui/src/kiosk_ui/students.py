"""Students the kiosk can find: "Where is Riya Menon?" -> the room their class is in right now, by the timetable.

The roster (``data/students.yaml``: names, register numbers, electives) says who is in which class. When a class
meets comes from the faculty timetable (rag-core's ``faculty.json``, which the admin dashboard keeps current): every
session whose line reads "<timetable_label> <CODE>[ LAB]" ("9.45 to 11.45 am - 5 MSAIM SP LAB"). An elective
session counts only for the students who take that elective; it is held in the elective's room, every other
session in the class's own classroom. A class list may not say who takes which elective (no ``electives:`` for a
student): then an elective period is answered with the choices and their rooms, never a guess at one of them.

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
    teachers: set[str] = field(default_factory=set)  # "faculty:<id>" of everyone with a session of this class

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
                        if fac.get("id"):
                            sc.teachers.add(f"faculty:{fac['id']}")
                        found.add(Session(t["day"], _hm(t["start_time"]), _hm(t["end_time"]), m.group(1).upper(),
                                          bool(m.group(2))))
            sc.sessions = sorted(found, key=lambda s: (DAYS.index(s.day) if s.day in DAYS else 9, s.start, s.code))

    # ---- who is the visitor asking about? -------------------------------------------------------------------

    def match(self, text: str, faculty_names: list[str] = ()) -> tuple[list[Student], bool]:
        """Students the question names: by register number, by the whole name as written (initials too), by two or more
        words of a name, or by one word that only a student's name has (not a teacher's: "Varghese" could be Dr Nisha
        Varghese). Best matches only, and whether the match is a strong one (a register number or two words of a name)."""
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
                whole = _tokens(name)
                n = len(whole)
                if n >= 2 and any(seq[i:i + n] == whole for i in range(len(seq) - n + 1)):
                    # the whole name as written, initials included ("P R Neha"): that's who they mean, even when
                    # the one long word left is also a teacher's name
                    score = max(score, n + 1)
                toks = {w for w in whole if len(w) >= 2}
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

    def knows_electives(self, s: Student) -> bool:
        """False when the roster doesn't say which electives this student takes (none listed, and the class has some)."""
        return bool(s.electives) or not self.classes[s.class_id].electives

    def sessions_for(self, s: Student) -> list[Session]:
        sc = self.classes[s.class_id]
        if not self.knows_electives(s):
            return list(sc.sessions)  # any elective could be theirs: answer() names the choices, not one room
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

    def student(self, reg: str) -> Student | None:
        return next((s for s in self.students if s.reg == reg), None)

    def answer(self, text: str, now: datetime, faculty_names: list[str] = (),
               room_name=lambda r: f"room {r}", absent=lambda reg, day: False) -> Answer | None:
        """The kiosk's answer to a question about a student, or None when the question names no student.
        absent(reg, date): a teacher or the office marked them absent that day (admin dashboard)."""
        found, strong = self.match(text, faculty_names)
        if not found or not (strong or _ASKING_WHERE.search(text) or self._just_the_name(text, found)):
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
        if absent(s.reg, now.date()):  # never the reason: it may be personal
            return Answer(f"{who} They have been marked absent today, so they are probably not in class. "
                          "If you need to reach them, please ask the receptionist at the desk.")
        unknown = not self.knows_electives(s)
        if current and unknown:
            core = [x for x in current if x.code not in sc.electives]
            if not core:  # an elective period, and we don't know which elective is theirs
                until = max(x.end for x in current)
                choices, several = self._choices(sc, current, room_name)
                if several:
                    return Answer(f"{who} By the timetable, their class has electives right now, until {until}: "
                                  f"{choices}. I don't know which one {s.name} takes, so I can't say which room.")
                return Answer(f"{who} By the timetable, their class has an elective right now, until {until}: "
                              f"{choices}, for the students who take it. I don't know whether {s.name} takes it.")
            current = core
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
            if unknown and x.code in sc.electives:  # the next period is an elective: name the choices, draw no route
                same = [y for y in sc.sessions if y.day == x.day and y.start == x.start and y.code in sc.electives]
                choices, several = self._choices(sc, same, room_name)
                text += (f" Their next class is an elective {when} at {x.start}: {choices}"
                         + (f". I don't know which one {s.name} takes." if several else ", for the students who take it."))
                return Answer(text)
            room = sc.room_for(x.code)
            text += (f" Their next class is {self._what(sc, x)} {when} at {x.start}, in {room_name(room)}. "
                     "I've shown you the way there on the map.")
            return Answer(text, room_id=f"room:{room.casefold()}")
        text += f" Their classroom is {room_name(sc.classroom)}. I've shown you the way there on the map."
        return Answer(text, room_id=f"room:{sc.classroom.casefold()}")

    @staticmethod
    def _just_the_name(text: str, found: list[Student]) -> bool:
        """The whole message is a student's name, or part of it ("Riya"): typed at a kiosk, that means "where is
        ...?". Anything else said with a single name ("thanks Riya") still needs a question. (A name given inside one
        of voice-memory's dialogues, "who is the message from?", never gets here: those turns are skipped.)"""
        said = set(_tokens(text))
        return bool(said) and any(said <= set(_tokens(name)) for s in found for name in s.names)

    @classmethod
    def _choices(cls, sc: SchoolClass, sessions: list[Session], room_name) -> tuple[str, bool]:
        """'MLOps in room 815 or Modern Optimization Techniques in the MCA Lab, room 811', and whether there is more
        than one choice. "ADA" and "ADA LAB" at the same time are one choice."""
        codes = {x.code: all(y.lab for y in sessions if y.code == x.code) for x in sessions}
        parts = [f"{cls._what(sc, Session('', '', '', c, lab))} in {room_name(sc.room_for(c))}" for c, lab in codes.items()]
        return (", ".join(parts[:-1]) + " or " + parts[-1] if len(parts) > 1 else parts[0]), len(parts) > 1

    @staticmethod
    def _what(sc: SchoolClass, x: Session) -> str:
        name = sc.subjects.get(x.code, x.code)
        return f"the {name} lab" if x.lab else name

