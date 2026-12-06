"""What the department office posts for visitors and students, answered by voice:

- **Class announcements**: "Any announcements for 5 MSc AIML?" -> the office's current announcements for that class
  (or its programme), then the ones for everyone. Classes are the ones with a classroom on this floor (the timetable's
  Rooms sheet: 808 = 5 MCA A ...), so "announcements for room 815" works too.
- **Lost and found**: "I lost my water bottle" -> the unclaimed items the office has listed that match, where they
  were found and where to collect them. Someone who found something is asked to hand it in.

Only what the office entered on the admin dashboard is said; nothing is guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

PROGRAMME_NAMES = {"MSAIM": "MSc AIML", "MCA": "MCA", "BCA": "BCA", "BSC": "BSc"}
DEFAULT_COLLECT = "the receptionist at the desk"
MAX_SPOKEN = 6  # announcements or items read out in one answer

# ---------- which class ----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ClassRef:
    programme: str  # "MCA", "MSAIM"
    semester: int | None
    section: str | None
    room: str | None = None  # its classroom on this floor

    @property
    def label(self) -> str:
        return " ".join(str(x) for x in (self.semester, PROGRAMME_NAMES.get(self.programme, self.programme),
                                          self.section) if x)


def floor_classes(rooms) -> list[ClassRef]:
    """Every class with a classroom on this floor (free_rooms.Room list), in room order."""
    return [ClassRef(r.programme, r.semester, r.section, r.number) for r in rooms
            if not r.lab and r.programme and r.semester]


def audiences(classes: list[ClassRef]) -> list[str]:
    """What an announcement can be for: a whole programme ("MCA"), then each class ("5 MCA A")."""
    programmes = dict.fromkeys(PROGRAMME_NAMES.get(c.programme, c.programme) for c in classes)
    return [*programmes, *(c.label for c in classes)]


def for_class(audience: str | None, c: ClassRef) -> bool:
    """Is an announcement for `audience` meant for class c? None (everyone) is handled by the caller."""
    if not audience:
        return False
    return audience.casefold() in (c.label.casefold(), PROGRAMME_NAMES.get(c.programme, c.programme).casefold())


_NORMALISE = [
    (re.compile(r"\bm\.?\s?sc\.?\s*(?:in\s+)?(?:ai\s*(?:and|&)?\s*ml|aiml|artificial intelligence(?: and machine learning)?)\b"), " msaim "),
    (re.compile(r"\b(?:ai\s*(?:and|&)\s*ml|aiml|ai ml|msaim)\b"), " msaim "),
    (re.compile(r"\bm\.?\s?c\.?\s?a\b\.?"), " mca "),
    (re.compile(r"\bb\.?\s?c\.?\s?a\b\.?"), " bca "),
    (re.compile(r"\b(\d+)\s*(?:st|nd|rd|th)\b"), r" \1 "),
]
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8}
_PROGRAMME_TOKENS = {"mca": "MCA", "msaim": "MSAIM", "bca": "BCA", "bsc": "BSC"}
_ROOM_NO = re.compile(r"\b(8\d\d)\b")


def named_classes(question: str, classes: list[ClassRef]) -> tuple[list[ClassRef], str | None]:
    """(the floor's classes the question names, what it named): "5 MSc AIML" -> that class; "MCA" -> every MCA class;
    "room 808" -> the class whose classroom it is. ([], None) when it names no class; ([], "3 BCA A") when it names one
    that has no classroom on this floor."""
    q = question.casefold()
    for pattern, repl in _NORMALISE:
        q = pattern.sub(repl, q)
    tokens = re.findall(r"[a-z]+|\d+", q)
    tokens = [str(_ORDINALS[t]) if t in _ORDINALS else t for t in tokens]
    for i, tok in enumerate(tokens):
        if tok not in _PROGRAMME_TOKENS:
            continue
        prog = _PROGRAMME_TOKENS[tok]
        sem = None
        for j in (i - 1, i - 2, i + 1, i + 2, i + 3):  # "5 mca", "5 sem mca", "mca 5", "mca sem 5"
            if 0 <= j < len(tokens) and tokens[j].isdigit() and 1 <= int(tokens[j]) <= 10:
                sem = int(tokens[j])
                break
        rest = [t for t in tokens[i + 1:i + 5] if not t.isdigit() and t not in ("sem", "semester", "section", "sec")]
        section = rest[0].upper() if rest and rest[0] in ("a", "b") else None
        found = [c for c in classes if c.programme == prog and (sem is None or c.semester == sem)
                 and (section is None or c.section is None or c.section == section)]
        said = " ".join(str(x) for x in (sem, PROGRAMME_NAMES.get(prog, prog), section) if x)
        return found, said
    for number in _ROOM_NO.findall(question):
        found = [c for c in classes if c.room == number]
        if found:
            return found, f"room {number}"
    return [], None


# ---------- announcements --------------------------------------------------------------------------------------------

_ASKS_NOTICE = re.compile(r"\b(announcements?|notices?|circulars?|notifications?)\b(?!\s*boards?)|"
                          r"\b(any|latest|new)\s+(news|updates?|information)\s+(for|about|from)\b|"
                          r"\banything\s+new\s+for\b", re.IGNORECASE)
_WHERE = re.compile(r"\bwhere\b", re.IGNORECASE)


def asks_announcements(text: str) -> bool:
    return bool(_ASKS_NOTICE.search(text)) and not _WHERE.search(text)


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _read_out(texts: list[str]) -> str:
    return " ".join(t if t.endswith((".", "!", "?")) else t + "." for t in texts[:MAX_SPOKEN])


def announcements_answer(question: str, current: list, classes: list[ClassRef]) -> str:
    """current: today's announcements (admin_store.Announcement), oldest first."""
    named, said = named_classes(question, classes)
    general = [a.text for a in current if not a.audience]
    if said and not named:
        floor = _join([c.label for c in classes]) if classes else "none"
        text = (f"I only have the department office's notices for the classes on this floor ({floor}), "
                f"not for {said}.")
        return text + (f" For everyone: {_read_out(general)}" if general else "")
    if named:
        mine = [a.text for a in current if a.audience and any(for_class(a.audience, c) for c in named)]
        who = said
        if said.startswith("room"):  # "announcements for room 815": say whose class that is
            who = f"{_join([c.label for c in named])} ({said})"
        text = (f"For {who}: {_read_out(mine)}" if mine
                else f"There are no announcements for {who} right now.")
        if general:
            text += f" For everyone: {_read_out(general)}"
        return text
    # no class named: everything current, the general ones first, then by class
    if not current:
        return ("There are no announcements from the department office right now. "
                "Ask me again with your class, for example: any announcements for 5 MSc AIML?")
    parts = [f"For everyone: {_read_out(general)}"] if general else []
    by_class: dict[str, list[str]] = {}
    for a in current:
        if a.audience:
            by_class.setdefault(a.audience, []).append(a.text)
    parts += [f"For {who}: {_read_out(texts)}" for who, texts in by_class.items()]
    return " ".join(parts)


# ---------- lost and found ------------------------------------------------------------------------------------------

_ASKS_LOST = re.compile(
    r"\blost\s*(?:and|&|n)\s*found\b|\blost (?:property|items?|things)\b"
    r"|\b(?:lost|misplaced|dropped|left behind)\s+(?:my|our|a|an|some|the)\b(?!\s+(?:way|route|direction))"
    r"|\bleft\s+(?:my|our)\b|\bforgot\s+(?:my|our)\b(?!\s+password)|\bcan'?t find my\b"
    r"|\b(?:any|some)\s?(?:one|body)\s+(?:has\s+|have\s+)?(?:found|seen|handed in|returned)\b"
    r"|\b(?:was|has been|been)\s+handed in\b|\bdid (?:any|some)\s?(?:one|body) (?:find|hand in|return)\b",
    re.IGNORECASE)
_FOUND_SOMETHING = re.compile(r"\b(?:i|we)\s+(?:have\s+|just\s+)?found\s+(?:a|an|this|some|the|someone'?s|somebody'?s)\b",
                              re.IGNORECASE)

# words for the same thing, so "mobile" finds the "phone" the office listed
_SAME = [
    {"phone", "mobile", "cellphone", "iphone", "smartphone", "cell"},
    {"bottle", "flask", "sipper", "tumbler"},
    {"earphone", "earphones", "headphone", "headphones", "earbud", "earbuds", "airpods", "headset", "buds"},
    {"charger", "adapter", "adaptor", "cable"},
    {"wallet", "purse"},
    {"glasses", "spectacles", "specs", "sunglasses", "eyeglasses"},
    {"id", "identity", "idcard"},
    {"bag", "backpack", "handbag", "sling"},
    {"key", "keys", "keychain"},
    {"watch", "smartwatch"},
    {"pendrive", "usb", "flashdrive", "drive"},
    {"book", "notebook", "textbook", "diary"},
    {"umbrella"},
    {"laptop"},
    {"calculator"},
    {"jacket", "sweater", "hoodie", "coat", "sweatshirt"},
    {"lunchbox", "tiffin", "lunch"},
]
_CANON = {w: sorted(group)[0] for group in _SAME for w in group}
_STOP = set("""a an the my our your his her their some any anyone anybody someone somebody one body i we you me us it
this that these those is are was were be been has have had do did does can could would will shall should may might
lost lose losing found find finding misplaced dropped left behind forgot forgotten handed hand in return returned
seen see and n or of on at to for from with by near inside here there today yesterday morning afternoon evening
please help thanks thank sir mam ma am madam where what which when who how kept keep office desk item items thing
things something property any anything someone's somebody's just also not no yes maybe think floor room class lab
colour color""".split())


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z]+", text.casefold()):
        if w in _STOP or len(w) < 2:
            continue
        w = _CANON.get(w, w)
        if w.endswith("s") and len(w) > 3 and w not in _CANON:
            w = _CANON.get(w[:-1], w[:-1])
        out.add(w)
    return out


# describe an item but don't say what it is: "my black one" must not match every black thing
_COLOURS = set("black white blue red green yellow pink purple grey gray brown orange silver golden gold steel small big "
               "large little new old dark light".split())


def asks_lost_found(text: str) -> bool:
    return bool(_ASKS_LOST.search(text) or _FOUND_SOMETHING.search(text))


def _day(d: date, today: date) -> str:
    if d == today:
        return "today"
    if (today - d).days == 1:
        return "yesterday"
    return f"on {d:%a %d %b}".replace(" 0", " ")


def _item(i, today: date) -> str:
    where = f" in {i.found_at}" if i.found_at and not i.found_at.casefold().startswith(("in ", "at ", "near ", "on ")) \
        else (f" {i.found_at}" if i.found_at else "")
    return f"a {i.item}, found{where} {_day(i.found_on, today)}"


def lost_found_answer(question: str, unclaimed: list, today: date) -> str:
    """unclaimed: admin_store.LostItem list, newest first."""
    if _FOUND_SOMETHING.search(question) and not _ASKS_LOST.search(question):
        return (f"Thank you! Please hand it in to {DEFAULT_COLLECT}. The office keeps a lost-and-found list, "
                "so its owner can ask me and collect it.")
    asked = _words(question)
    things = asked - _COLOURS
    if things:
        matches = [i for i in unclaimed if things & _words(i.item)]
        if matches:
            text = f"Yes, the office has {_join([_item(i, today) for i in matches[:3]])}."
            places = list(dict.fromkeys(i.collect_from for i in matches[:3]))
            text += f" You can collect {'it' if len(matches) == 1 else 'them'} from {_join(places)}"
            return text + "; you may be asked to describe it or show your ID card."
        text = "Nothing like that has been handed in to the office yet."
        if unclaimed:
            text += f" Items handed in so far: {_join([i.item for i in unclaimed[:MAX_SPOKEN]])}."
        return text + (f" Please tell {DEFAULT_COLLECT} what you lost and where, so they can "
                       "let you know if it turns up.")
    if not unclaimed:
        return (f"Nothing is waiting in lost and found right now. If you have lost something, please tell "
                f"{DEFAULT_COLLECT} what it is and where you last had it.")
    places = list(dict.fromkeys(i.collect_from for i in unclaimed[:MAX_SPOKEN]))
    return (f"Lost and found has {_join([_item(i, today) for i in unclaimed[:MAX_SPOKEN]])}. "
            f"Collect from {_join(places)}; you may be asked to describe the item or show your ID card. "
            "Tell me what you lost and I'll check for it.")
