"""Read-only view of rag-core's faculty data, for two things the screen adds to a turn.

1. **Routes for people and places.** voice-memory's ``room_ids`` only carry rooms the question named ("room 874").
   For "where is Dr Nisha Varghese?" the room is in the answer text. A faculty member's 8th-floor office
   becomes a route only when the turn was *answered*, the entity is linked (not ambiguous), and the answer
   itself names that room: the map never shows anything the receptionist didn't say.
2. **Clarification buttons.** "Which one do you mean: Dr A or Dr B?" arrives with no ``options``; the
   names in the answer become buttons, in the order spoken.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

_TITLE = r"(?:(Dr|Fr|Prof|Mr|Ms|Mrs)\.?\s+)?"
_PLACE_ROOM = re.compile(r"\bis in room (\d{3,4}[A-Z]?)\b")  # rag-core's place sentence; not "office room 871"


@dataclass
class FacultyDirectory:
    names: dict[str, str] = field(default_factory=dict)  # canonical id -> full name without title
    rooms: dict[str, str] = field(default_factory=dict)  # canonical id -> 8th-floor office room ("874")
    display: dict[str, str] = field(default_factory=dict)  # canonical id -> "Dr Nisha Varghese"
    classes: dict[str, list[dict]] = field(default_factory=dict)  # canonical id -> timetable rows (day, start, end)
    consultation: dict[str, list[dict]] = field(default_factory=dict)  # canonical id -> consultation slots
    gender: dict[str, str] = field(default_factory=dict)  # canonical id -> "female" / "male", from the faculty sheet

    @classmethod
    def load(cls, faculty_json: Path) -> FacultyDirectory:
        d = cls()
        if not faculty_json.exists():
            return d
        for fac in json.loads(faculty_json.read_text(encoding="utf-8")).get("faculty", []):
            cid = f"faculty:{fac['id']}"
            d.names[cid] = fac["full_name"]
            d.display[cid] = f"{fac['title']} {fac['full_name']}" if fac.get("title") else fac["full_name"]
            if str(fac.get("gender") or "").casefold() in ("female", "male"):
                d.gender[cid] = str(fac["gender"]).casefold()
            loc = fac.get("location") or {}
            if isinstance(loc, dict) and loc.get("on_8th_floor") and loc.get("room"):
                d.rooms[cid] = str(loc["room"])
            d.classes[cid] = [{"day": t["day"], "start": t["start_time"], "end": t["end_time"],
                               "what": t.get("subject_code") or "a class"}
                              for t in fac.get("timetable") or [] if t.get("day") and t.get("start_time") and t.get("end_time")]
            d.consultation[cid] = [s for s in (fac.get("consultation_hours") or {}).get("slots") or []
                                   if s.get("day") and s.get("start") and s.get("end")]
        return d

    def people_in(self, room: str) -> list[str]:
        """Canonical ids of the faculty whose 8th-floor office is this room ('874'), in name order."""
        key = room.strip().casefold()
        return sorted((cid for cid, r in self.rooms.items() if r.casefold() == key), key=lambda c: self.names[c])

    def status(self, cid: str, now: datetime) -> str | None:
        """What the faculty sheet's timetable says about this person right now, in words, or None when it says
        nothing (no class, no consultation hours now). It is the timetable, not where they actually are."""
        day, hhmm = now.strftime("%A"), now.strftime("%H:%M")
        for s in self.consultation.get(cid, []):
            if s["day"] == day and _hm(s["start"]) <= hhmm < _hm(s["end"]):
                return f"Consultation hours now, until {_hm(s['end'])}"
        for c in self.classes.get(cid, []):
            if c["day"] == day and _hm(c["start"]) <= hhmm < _hm(c["end"]):
                return f"Teaching now ({c['what']}) until {_hm(c['end'])}, so may not be in the cabin"
        return None

    def next_consultation(self, cid: str, now: datetime) -> str | None:
        """The next consultation slot from now within a week: 'Wednesday 11:45-12:45' ('today 14:00-15:00')."""
        days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        today, hhmm = now.weekday(), now.strftime("%H:%M")
        best: tuple[int, str, dict] | None = None
        for s in self.consultation.get(cid, []):
            if s["day"] not in days:
                continue
            ahead = (days.index(s["day"]) - today) % 7
            if ahead == 0 and _hm(s["start"]) <= hhmm:
                ahead = 7
            key = (ahead, _hm(s["start"]), s)
            if best is None or key[:2] < best[:2]:
                best = key
        if best is None:
            return None
        ahead, _, s = best
        when = "today" if ahead == 0 else "tomorrow" if ahead == 1 else s["day"]
        return f"{when} {_hm(s['start'])}-{_hm(s['end'])}"

    def rooms_in_answer(self, turn: dict) -> list[str]:
        if turn.get("outcome") != "answered" or turn.get("escalate"):
            return []
        answer = turn.get("answer") or ""
        out = []
        for e in turn.get("entities") or []:
            room = self.rooms.get(e.get("canonical_id") or "")
            if room and re.search(rf"\b{re.escape(room)}\b", answer, re.IGNORECASE):
                rid = f"room:{room.casefold()}"
                if rid not in out:
                    out.append(rid)
        # A place from the dataset's Rooms sheet ("where is the MCA lab?", "which room is 5th sem MCA section A?"):
        # rag-core answers "MCA Lab is in room 811". The class teacher's "office room 871" never matches.
        place_q = turn.get("intent") == "find_room" or any(
            e.get("type") == "facility" and e.get("canonical_id") for e in turn.get("entities") or [])
        if place_q:
            for m in _PLACE_ROOM.finditer(answer):
                rid = f"room:{m.group(1).casefold()}"
                if rid not in out:
                    out.append(rid)
        return out

    def _named(self, text: str) -> list[tuple[str, str]]:
        """(canonical id, the name as written) for every faculty member named in the text, in order."""
        by_name = {name: cid for cid, name in self.names.items()}
        found: list[tuple[int, int, str, str]] = []
        for name in sorted(by_name, key=len, reverse=True):  # longest first: no partial overlaps
            for m in re.finditer(_TITLE + re.escape(name) + r"\b", text):
                if not any(s <= m.start() < e for s, e, _, _ in found):
                    found.append((m.start(), m.end(), by_name[name], m.group(0)))
        found.sort()
        return [(cid, written) for _, _, cid, written in found]

    def clarification_options(self, turn: dict) -> list[str]:
        if turn.get("outcome") != "clarification" or turn.get("options"):
            return list(turn.get("options") or [])
        found = self._named(turn.get("answer") or "")
        return [written for _, written in found] if len(found) >= 2 else []

    def people_in_answer(self, turn: dict) -> list[str]:
        """Canonical ids of the faculty an answer named ("DSA is taught by Dr A, Dr B ..."), in order, once each."""
        if turn.get("outcome") not in ("answered", "clarification"):
            return []
        return list(dict.fromkeys(cid for cid, _ in self._named(turn.get("answer") or "")))

    def which_person(self, turn: dict, last_people: list[str]) -> tuple[str, list[str]] | None:
        """"What other subjects does she teach?" right after an answer naming several faculty: voice-memory can't tell
        who "she" is and gives up. Ask which one instead, each button the question with the name filled in. "she/her"
        keeps the women among them, "he/him/his" the men (the faculty sheet's Gender column). None when the question has
        no unresolved pronoun or the last answer named fewer than two people."""
        if turn.get("outcome") == "answered" and not turn.get("escalate"):
            return None
        asked = turn.get("question") or turn.get("transcript") or ""
        m = _PRONOUN.search(asked)
        if m is None or len(last_people) < 2:  # one person named: voice-memory resolves "she" itself
            return None
        word = m.group(1).casefold()
        want = "female" if word in ("she", "her", "hers", "herself") else "male" if word in ("he", "him", "his", "himself") else None
        people = [cid for cid in last_people if want is None or self.gender.get(cid) in (want, None)]
        if not people:
            return None
        options = [_fill(asked, m, self.display.get(cid, self.names[cid])) for cid in people]
        names = [self.display.get(cid, self.names[cid]) for cid in people]
        if len(people) == 1:
            return f"Do you mean {names[0]}?", options
        listed = ", ".join(names[:-1]) + " or " + names[-1]
        return f"Which one do you mean: {listed}?", options


_PRONOUN = re.compile(r"\b(she|he|her|him|his|hers|herself|himself|they|them|their)\b", re.IGNORECASE)
# after "her" these words mean "her" is the object ("can I meet her now"), not "her office"
_NOT_A_NOUN = {"now", "today", "tomorrow", "please", "in", "at", "on", "about", "for", "to", "the", "a", "an", "and",
               "or", "if", "when", "where", "there", "here", "again", "also", "too", "teach", "teaches"}


def _fill(question: str, m: re.Match, name: str) -> str:
    """The question with the pronoun replaced by the name: 'does she teach' -> 'does Dr X teach',
    'her office' -> "Dr X's office", 'meet her' -> 'meet Dr X'."""
    word = m.group(1).casefold()
    after = question[m.end():].split()
    nxt = re.sub(r"\W", "", after[0]).casefold() if after else ""
    possessive = word in ("his", "their", "hers") or (word == "her" and nxt and nxt not in _NOT_A_NOUN)
    text = question[:m.start()] + (f"{name}'s" if possessive and word != "hers" else name) + question[m.end():]
    text = text.strip()
    return text[0].upper() + text[1:] if text else text


def _hm(value: str) -> str:
    """'9:45' / '09:45' / '9.45' -> '09:45', so times compare as strings."""
    h, _, m = value.strip().replace(".", ":").partition(":")
    return f"{int(h):02d}:{int(m or 0):02d}"
