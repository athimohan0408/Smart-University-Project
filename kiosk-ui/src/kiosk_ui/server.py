"""Kiosk web server: serves the kiosk screen and the analytics dashboard, and talks to voice-memory.

Run: ``python -m kiosk_ui`` (api.host:api.port, default 127.0.0.1:8002), with voice-memory's API running.

- ``GET  /``                 kiosk screen          ``GET /dashboard``  analytics dashboard
- ``POST /api/turn``         ``{"session_id", "text", "chosen_option"?, "at"?}`` -> ``{"turn": TurnResult, "routes": [...],
                             "position"?}``. ``at`` is a map place id ("facility:lift-north") from a sign's QR code: routes then
                             start there unless the visitor says otherwise, and "Where am I?" answers from it.
- ``POST /api/turn/audio``   multipart ``session_id`` + ``audio`` (16-bit PCM WAV) [+ ``at``] -> same as /api/turn
- ``GET  /api/position``     ``?at=facility:lift-north`` -> where that is, in words, and what is close by
- ``POST /api/receptionist`` ``{"session_id"}``: the "Talk to the receptionist" button; it also emails the receptionist
                             set on the admin dashboard (mailer.py), as does a spoken hand-off
- ``POST /api/session/reset`` ``{"session_id"}``: a new visitor
- ``GET  /api/map?from=``    floor map for drawing   ``GET /api/route/{place_id}?from=``  one route
- ``GET  /api/nearest/{what}?from=``  route to the nearest lift / stairs / washroom / water
- ``GET  /api/places``       every place (Explore the floor, phone page)   ``GET /api/place/{id}``  a place card
- ``POST /api/feedback``     ``{"session_id", "turn_id", "helpful"}``: thumbs up / down under an answer
- ``GET  /go?from=&to=``     the phone walkthrough (QR stickers at the lifts)   ``GET /qr``  printable stickers
- ``GET  /admin``            the admin dashboard (API under /api/admin, see admin_api.py)
- ``GET  /faculty``          the faculty dashboard: classrooms through the day, book a free one (same sign-in)
- ``GET  /api/announcements``  what the office announces on the kiosk today (``audience``: a class, or null for everyone), and who is on leave
                             (``kind`` "leave", from the faculty status the office or the faculty member set)
- ``GET  /api/analytics?days=7``  dashboard numbers   ``GET /api/health``

``from`` is where the route starts: ``kiosk`` (the default) or a lift / staircase in the map's ``starts``.

Languages: a visitor may type or speak Hindi, Kannada, Malayalam, Telugu or Tamil; voice-memory understands it and
answers in the same language (``turn.language``). The sentences this server writes itself (a route, a facility, a
notice) are translated by voice-memory too, and ``/api/speak?lang=`` reads them in that language.
- ``GET  /api/reception?lang=kn``  the "receptionist is away" notice for the screen, and who to meet instead
- ``GET  /api/languages``          the languages on offer

The browser only ever talks to this server, so voice-memory needs no CORS and can stay on localhost.
"""

from __future__ import annotations

import json
import re
import socket
import time
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from kiosk_ui.admin_api import create_admin_router
from kiosk_ui.admin_store import AdminStore
from kiosk_ui.analytics import Dashboard, load_and_compute
from kiosk_ui.config import MODULE_ROOT, Settings, get_settings
from kiosk_ui.directory import FacultyDirectory
from kiosk_ui.eventlog import EventLog
from kiosk_ui.greeting import Greeting, Voice
from kiosk_ui.navigation import NEAREST, FloorMap, Position, Route
from kiosk_ui.places import PlaceBook, PlaceCard, PlaceSummary
from kiosk_ui.free_rooms import RoomBook, asks_free_room
from kiosk_ui.mailer import Mailer
from kiosk_ui.notices import announcements_answer, asks_announcements, asks_lost_found, floor_classes, lost_found_answer
from kiosk_ui import reception as reception_mod
from kiosk_ui.students import StudentBook

STATIC = Path(__file__).resolve().parent / "static"
PANORAMAS = "panoramas"  # data/panoramas/ next to the map file: 360-degree photos, served at /panoramas/
PHOTOS = "photos"  # data/photos/ next to the map file: phone photos of doors and landmarks, served at /photos/
SORRY = ("I'm sorry, I'm having trouble answering right now. "
         "Please speak to the receptionist at the desk.")
# "where is room 815?" that the knowledge base can't answer, but the floor map can
_ROOM_NUMBER = re.compile(r"\b(\d{3}[a-z]?)\b", re.IGNORECASE)
_WHERE = re.compile(r"\b(where|how (do|can) i (get|go|reach|find)|way to|directions?|find|locate|reach)\b", re.IGNORECASE)
# "Where am I?": answered from the floor map, whatever the receptionist service made of it
_WHERE_AM_I = re.compile(
    r"\bwhere\s+(?:am\s+i|are\s+we|exactly\s+am\s+i)\b|\bwhere\s+is\s+this(?:\s+place)?\s*[?.!]*$|"
    r"\bwhat\s+(?:floor|place|block)\s+(?:is\s+this|am\s+i\s+on)\b|\bwhich\s+(?:floor|block)\s+(?:is\s+this|am\s+i\s+on)\b|"
    r"\bi(?:'m|\s+am)\s+lost\b|\bi\s+(?:don'?t|do\s+not)\s+know\s+where\s+i\s+am\b",
    re.IGNORECASE,
)
_REQUEST_DIALOGUE = "[message or meeting request]"  # what the event log keeps of a "leave a message" / "book a meeting" turn
# a question about WHERE a place is, as opposed to what it is or when it is open
_LOCATION = re.compile(r"\b(where|how\s+(?:do|can|to)\s+(?:i\s+)?(?:get|go|reach|find)|way\s+to|directions?|find|locate|reach|"
                       r"nearest|closest|near|is\s+there|are\s+there|take\s+me|guide\s+me|show\s+me)\b", re.IGNORECASE)
_WASHROOM = re.compile(r"\b(washrooms?|restrooms?|toilets?|bathrooms?|loo)\b", re.IGNORECASE)
_NOT_WHERE = re.compile(r"\b(phone|number of|email|mail|contact|hours?|free|available|timetable|class(es)?|teach)", re.IGNORECASE)


def lan_address() -> str | None:
    """This computer's address on the local network (the Wi-Fi), for QR codes phones can open. No packet is sent:
    connecting a UDP socket only asks the OS which interface would be used."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith(("127.", "0.")) else ip


def page(name: str) -> HTMLResponse:
    """An HTML page whose /static/ links carry the files' version, so a browser never runs stale code."""
    version = format(max(int(p.stat().st_mtime) for p in STATIC.iterdir() if p.is_file()), "x")
    html = (STATIC / name).read_text(encoding="utf-8")
    html = re.sub(r'(/static/[\w.-]+\.(?:js|css))"', rf'\1?v={version}"', html)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


class TurnIn(BaseModel):
    session_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    chosen_option: bool = False  # the visitor tapped a clarification button instead of typing/speaking
    at: str | None = None  # a map place id from a sign's QR code: where this visitor is standing
    language: str | None = None  # the language button the visitor tapped (typed words always win)


class SessionIn(BaseModel):
    session_id: str = Field(min_length=1)
    language: str | None = None


class TranslateIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    language: str = Field(min_length=2, max_length=3)  # English text in, this language out


class FeedbackIn(BaseModel):
    session_id: str = Field(min_length=1)
    turn_id: str | None = None
    helpful: bool


class TurnOut(BaseModel):
    turn: dict
    routes: list[Route]
    off_map_rooms: list[str] = Field(description="room ids in the answer that aren't on this floor's map")
    notices: list[str] = Field(default_factory=list, description="the office's notes on this answer: a person on "
                               "leave, a closed room")
    position: Position | None = Field(default=None, description="Set for 'Where am I?': where they are, to mark on the map.")


def create_app(settings: Settings | None = None, *, transport: httpx.BaseTransport | None = None,
               rag_transport: httpx.BaseTransport | None = None, mailer: Mailer | None = None) -> FastAPI:
    settings = settings or get_settings()
    fmap = FloorMap.load(settings.map.file)
    store = AdminStore(settings.admin.data_dir)
    mailer = mailer or Mailer(MODULE_ROOT / ".env", settings.admin.data_dir / "mail.jsonl")
    info_file = settings.map.places_info or settings.map.file.parent / "places_info.yaml"
    # the faculty sheet and place cards, replaced when the office publishes a new timetable
    students_file = settings.map.students or settings.map.file.parent / "students.yaml"
    kb = SimpleNamespace(directory=None, book=None, students=None, rooms=None)

    def refresh_kb() -> None:
        kb.directory = FacultyDirectory.load(settings.kb.faculty_json)
        kb.book = PlaceBook.load(fmap, info_file, kb.directory, store)
        kb.students = StudentBook.load(students_file, settings.kb.faculty_json)
        kb.rooms = RoomBook.load(settings.admin.timetable_file, settings.kb.faculty_json, kb.students)

    refresh_kb()
    log = EventLog(settings.logs.ui_events, settings.kiosk.id)
    greeting = Greeting(settings.kiosk.greeting)
    voice = Voice(settings.kiosk.speak)
    state: dict[str, httpx.Client] = {}
    last_people: dict[str, list[str]] = {}  # session -> the faculty the last answer named, for "what does she teach?"
    history: dict[str, list[tuple[str, str]]] = {}  # session -> its last questions and answers, for the receptionist
    emailed: dict[str, float] = {}  # session -> when the receptionist was last emailed about it (no double mails)

    def remember(session_id: str, turn: dict) -> None:
        if str(turn.get("outcome", "")).startswith("task") or turn.get("outcome") in ("handoff", "social", "no_speech"):
            return  # names, messages and contacts the visitor dictated are never passed on
        q = (turn.get("transcript") or turn.get("question") or "").strip()
        if q:
            history.setdefault(session_id, []).append((q, (turn.get("answer") or "").strip()))
            history[session_id] = history[session_id][-5:]
        while len(history) > 500:
            history.pop(next(iter(history)))

    def ticket_id(t) -> str | None:  # voice-memory's Ticket: {"ticket_id": ...}
        if isinstance(t, dict):
            return t.get("ticket_id") or t.get("id")
        return t if isinstance(t, str) else None

    def notify_receptionist(session_id: str, ticket: str | None = None) -> str | None:
        """Email the receptionist set on the admin dashboard that a visitor at this kiosk wants them; returns their
        name, or None when no receptionist is set. Sent in the background: the visitor never waits for it."""
        contact = store.state.receptionist
        if contact is None:
            return None
        if time.time() - emailed.get(session_id, 0) < 120:  # the button pressed twice: one email is enough
            return contact.name
        emailed[session_id] = time.time()
        now = datetime.now()
        lines = ["A visitor at the 8th floor kiosk (Central Block) has asked for the receptionist.", "",
                 f"When: {now:%a %d %b %Y, %I:%M %p}".replace(" 0", " "), f"Kiosk: {settings.kiosk.id}"]
        if ticket:
            lines.append(f"Ticket: {ticket}")
        asked = history.get(session_id, [])
        if asked:
            lines += ["", "What they asked the kiosk:"]
            for i, (q, a) in enumerate(asked, 1):
                lines += [f"{i}. {q}"] + ([f"   Kiosk answered: {a}"] if a else [])
        else:
            lines += ["", "They asked for you before asking the kiosk anything."]
        lines += ["", "Please go to the kiosk, or call the visitor over to the desk.", "",
                  "-- Sent automatically by the 8th Floor AI Receptionist. Replies to this email are not read."]
        mailer.send_later(contact.name, contact.email, "A visitor at the 8th floor kiosk needs help",
                          "\n".join(line for line in lines if line is not None), "receptionist_call")
        log.append("receptionist_emailed", session_id)
        return contact.name

    def reception_ctx() -> dict | None:
        """The receptionist's state for voice-memory: None while they are at the desk."""
        return reception_mod.context(store, kb.directory, date.today())

    def vm_translate(texts: list[str], lang: str) -> list[str]:
        """English sentences this server wrote, in the visitor's language (voice-memory translates and checks them)."""
        if lang in (None, "en") or not texts:
            return texts
        try:
            r = http().post("/translate/batch", json={"texts": texts, "language": lang}, timeout=90)
            r.raise_for_status()
            return r.json()["texts"]
        except (httpx.HTTPError, ValueError, KeyError):
            return texts  # better the English sentence than none

    def localize_turn(turn: dict, routes: list[Route], notes: list[str], lang: str) -> tuple[list[Route], list[str]]:
        """Everything on screen that this server (not voice-memory) wrote: the directions, their names, the notices."""
        if lang == "en":
            return routes, notes
        texts = [*notes]
        for r in routes:
            texts += [*r.steps, r.destination or "", r.origin_name or ""]
        out = vm_translate([t for t in texts if t], lang)
        it = iter(out)
        notes = [next(it) for _ in notes]
        done = []
        for r in routes:
            steps = [next(it) for _ in r.steps]
            dest = next(it) if r.destination else r.destination
            orig = next(it) if r.origin_name else r.origin_name
            done.append(r.model_copy(update={"steps": steps, "destination": dest, "origin_name": orig}))
        return done, notes

    def notify_coordinator(session_id: str, ticket: str | None = None) -> str | None:
        """The receptionist is away: email the programme coordinator that a visitor has been sent to them. Returns their
        name when an email was queued."""
        entry = reception_mod.main_coordinator(store)
        if entry is None or not entry.email:
            return None
        if time.time() - emailed.get(f"coord:{session_id}", 0) < 120:
            return entry.name
        emailed[f"coord:{session_id}"] = time.time()
        status = store.state.reception
        now = datetime.now()
        lines = ["A visitor at the 8th floor kiosk (Central Block) wanted the receptionist, who is "
                 f"{'on leave' if status and status.reason == 'leave' else 'not available'}"
                 f"{f' until {status.until:%a %d %b %Y}' if status and status.until else ''}. "
                 "The kiosk has sent them to you, as the programme coordinator.", "",
                 f"When: {now:%a %d %b %Y, %I:%M %p}".replace(" 0", " "), f"Kiosk: {settings.kiosk.id}"]
        if ticket:
            lines.append(f"Ticket: {ticket}")
        asked = history.get(session_id, [])
        lines += ["", "What they asked the kiosk:" if asked else "They asked for the receptionist before asking anything else."]
        for i, (q, a) in enumerate(asked, 1):
            lines += [f"{i}. {q}"] + ([f"   Kiosk answered: {a}"] if a else [])
        lines += ["", "-- Sent automatically by the 8th Floor AI Receptionist. Replies to this email are not read."]
        mailer.send_later(entry.name, entry.email, "A visitor at the 8th floor kiosk needs help",
                          "\n".join(lines), "coordinator_call")
        log.append("coordinator_emailed", session_id)
        return entry.name

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # one keep-alive connection to voice-memory (a new connection per request costs ~200 ms on Windows)
        state["http"] = httpx.Client(base_url=settings.upstream.voice_memory_url,
                                     timeout=settings.upstream.timeout_s, transport=transport)
        if settings.kiosk.speak:
            greeting.warm_up()
        yield
        state.pop("http").close()

    app = FastAPI(title="kiosk-ui: CHRIST University 8th floor receptionist screen", version="0.1.0",
                  lifespan=lifespan)

    @app.middleware("http")
    async def revalidate_static(request, call_next):
        # the kiosk browser runs for weeks: make it re-check (ETag, usually a 304) so an update shows up
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    panorama_dir = settings.map.file.parent / PANORAMAS
    panorama_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/panoramas", StaticFiles(directory=panorama_dir), name="panoramas")
    photo_dir = settings.map.file.parent / PHOTOS
    photo_dir.mkdir(parents=True, exist_ok=True)
    uploads = settings.admin.data_dir / "photos"  # door photos uploaded from the admin dashboard (admin-*.jpg)

    @app.get("/photos/{name}", include_in_schema=False)
    def photo(name: str) -> FileResponse:
        """A photo: the team's in data/photos/, or one uploaded from the admin dashboard."""
        folder = uploads if name.startswith("admin-") else photo_dir
        path = (folder / name).resolve()
        if path.parent != folder.resolve() or not path.is_file():
            raise HTTPException(status_code=404, detail="no such photo")
        return FileResponse(path, headers={"Cache-Control": "max-age=3600"})

    def http() -> httpx.Client:
        if "http" not in state:  # used outside the lifespan (e.g. a TestClient without `with`)
            state["http"] = httpx.Client(base_url=settings.upstream.voice_memory_url,
                                         timeout=settings.upstream.timeout_s, transport=transport)
        return state["http"]

    def dress(route: Route) -> Route:
        """The office's door photo on the last step (when it uploaded one for this place)."""
        place = fmap.place(route.place_id)
        if place is not None and (photo := store.state.photos.get(place.id)) and route.step_photos:
            route = route.model_copy(update={"step_photos": [*route.step_photos[:-1], photo]})
        return route

    def notices(turn: dict, routes: list[Route]) -> list[str]:
        """What the office has said that this answer should carry: a person on leave, a closed room."""
        out, now = [], datetime.now()
        if turn.get("outcome") == "answered":
            for e in turn.get("entities") or []:
                cid = e.get("canonical_id") or ""
                if cid.startswith("faculty:") and (s := store.status_now(cid, now)):
                    out.append(f"{kb.directory.display.get(cid, e.get('text'))}: {s} (from the department office).")
        for r in routes:
            if (c := store.closure_now(r.place_id, now.date())) is not None:
                until = f" until {c.until:%a %d %b}".replace(" 0", " ") if c.until else ""
                out.append(f"{r.destination or r.label} is closed{until}: {c.reason}.")
            for b in kb.book.booked_today(r.place_id, now):  # a faculty booking (Faculty page)
                out.append(f"{r.destination or r.label} is booked. {b}.")
        return list(dict.fromkeys(out))

    def say(turn: dict, text: str, **fields) -> bool:
        turn.update(answer=text, speech=text, audio_wav_base64=None,  # the screen fetches the voice: /api/speak
                    escalate=False, escalate_reason=None, ticket=None, kb_escalate_reason="not_in_kb",
                    **{"outcome": "answered", "options": [], "room_ids": [], "answered_by": "kiosk_floor_map", **fields})
        return True

    def answer_facility(turn: dict, asked: str, origin_id: str | None) -> bool:
        """"Where is the lift / the washroom / drinking water / the staircase / the CCD café?": the nearest one, from the
        floor plan, with a route. Only where a place is; whether it is open, working or free is never claimed."""
        found = fmap.find_by_name(asked)
        found = [p for p in found if p.kind != "room"]
        if not found:
            if _WASHROOM.search(asked):  # a washroom, but whose? ask, don't guess
                return say(turn, "Which washroom do you need: the Gents or the Ladies?", outcome="clarification",
                           options=["Where is the Gents washroom?", "Where is the Ladies washroom?"])
            return False
        start_place = fmap.origin_place(origin_id)
        here = start_place.origin_name if start_place else fmap.start_name
        options = []
        for place in found:
            if start_place is not None and place.id == start_place.id:
                continue  # they are standing at it
            if (r := fmap.route(place.id, origin_id)) is not None:
                options.append((r.length_m, place, r))
        if not options:
            place = found[0]
            where = (fmap.whereabouts(place.id) or "").replace(" · ", ", ")
            if start_place is not None and place.id == start_place.id:
                return say(turn, f"You are at {here}.")
            return say(turn, f"{place.spoken_name} is here on the 8th floor, {where}. "
                             "I can't draw the way there on the map yet.")
        length, place, route = min(options, key=lambda o: o[0])
        where = (fmap.whereabouts(place.id) or "").replace(" · ", ", ")
        others = [p.origin_name for p in found if p.id != place.id and p.id != (start_place.id if start_place else None)]
        distance = f"about {max(1, round(length))} m from {here}, {where}. I've shown you the way on the map."
        if len(found) == 1:  # only one on the floor: no "nearest"
            text = f"{place.spoken_name} is {distance}"
        else:
            text = f"The nearest {place.aliases[0] if place.aliases else place.label.lower()} is {place.origin_name}, {distance}"
        if others:
            text += " This floor also has " + (", ".join(others[:-1]) + " and " + others[-1] if len(others) > 1 else others[0]) + "."
        return say(turn, text, room_ids=[place.id])

    def answer_from_map(turn: dict, origin_id: str | None = None) -> bool:
        """A place on the floor map that the knowledge base doesn't hold (rooms 808-815, the MCA Lab, a lift, a washroom,
        drinking water ...): say where it is, from the department's floor plan, instead of "I can't find it". Only for
        "where is ...?" questions; it never says what a room is or who is in it."""
        if turn.get("parts"):  # several questions in one reply: replacing it would drop the other answers
            return False
        if not (turn.get("escalate") and turn.get("escalate_reason") == "not_in_kb"):
            return False
        asked = f"{turn.get('transcript') or ''} {turn.get('question') or ''}"
        if _NOT_WHERE.search(asked):
            return False
        if _LOCATION.search(asked) and answer_facility(turn, asked, origin_id):
            return True
        if not (turn.get("intent") == "find_room" or _WHERE.search(asked)):
            return False
        named = [p for p in fmap.find_by_name(asked) if p.kind == "room"]  # "the MCA lab"
        numbered = (fmap.place(f"room:{n}") for n in dict.fromkeys(m.group(1).casefold() for m in _ROOM_NUMBER.finditer(asked)))
        for place in [*named, *numbered]:
            if place is None or place.kind != "room" or not place.routable:
                continue
            number_shown, _, what = (part.strip() for part in place.label.partition("·"))
            name = f"Room {number_shown}, the {what}," if what else f"Room {number_shown}"
            where = (fmap.whereabouts(place.id) or "").replace(" · ", ", ")
            text = f"{name} is here on the 8th floor, {where}. I've shown you the way on the map."
            turn.update(answer=text, speech=text, audio_wav_base64=None,
                        outcome="answered", escalate=False, escalate_reason=None, options=[], ticket=None,
                        room_ids=[place.id], answered_by="kiosk_floor_map", kb_escalate_reason="not_in_kb")
            return True
        return False

    def room_name(number: str) -> str:
        """'811' -> 'the MCA Lab, room 811'; '815' -> 'room 815'."""
        place = fmap.place(f"room:{number.casefold()}")
        _, _, what = (part.strip() for part in place.label.partition("·")) if place else ("", "", "")
        return f"the {what}, room {number}" if what else f"room {number}"

    def answer_student(turn: dict) -> bool:
        """"Where is Riya Menon?": the room the student's class is in now, by the class timetable and their
        electives (data/students.yaml). Never where they actually are, never their contact details."""
        if turn.get("parts") or str(turn.get("outcome", "")).startswith("task"):
            return False
        asked = turn.get("transcript") or turn.get("question") or ""
        found = kb.students.answer(asked, datetime.now(), list(kb.directory.names.values()), room_name,
                                   absent=lambda reg, day: store.absent_on(reg, day) is not None)
        if found is None:
            return False
        return say(turn, found.text, outcome=found.outcome, options=found.options, entities=[],
                   room_ids=[found.room_id] if found.room_id and fmap.place(found.room_id) else [],
                   answered_by="kiosk_students")

    def answer_free_room(turn: dict, origin_id: str | None) -> bool:
        """"Is there a free classroom for group study?" / "is room 812 free at 2 pm?": from the class timetable
        (free_rooms.py), nearest first, with a route. Never claims more than the timetable says."""
        if turn.get("parts") or str(turn.get("outcome", "")).startswith("task"):
            return False
        asked = turn.get("transcript") or turn.get("question") or ""
        if not asks_free_room(asked):
            return False

        def distance(r) -> float:
            route = fmap.route(r.id, origin_id)
            return route.length_m if route else float("inf")

        found = kb.rooms.answer(asked, datetime.now(), lambda r: room_name(r.number), distance,
                                lambda r: store.closure_now(r.id, date.today()),
                                lambda r, day, hhmm: store.opening_at(r.number, day, hhmm),
                                lambda r, day: store.bookings_on(r.number, day))
        if found is None:
            return False
        return say(turn, found.text, entities=[], intent="find_room",
                   room_ids=[found.room_id] if found.room_id and fmap.place(found.room_id) else [],
                   answered_by="kiosk_free_rooms")

    def answer_notices(turn: dict) -> bool:
        """"Any announcements for 5 MSc AIML?" / "I lost my water bottle": from what the office entered on the admin
        dashboard (notices.py): today's announcements for that class and for everyone; the unclaimed lost-and-found
        items."""
        if turn.get("parts") or str(turn.get("outcome", "")).startswith("task"):
            return False
        asked = turn.get("transcript") or turn.get("question") or ""
        today = date.today()
        if asks_lost_found(asked):
            return say(turn, lost_found_answer(asked, store.lost_unclaimed(), today), entities=[],
                       answered_by="kiosk_lost_found")
        if asks_announcements(asked):
            text = announcements_answer(asked, store.announcements_now(today), floor_classes(kb.rooms.rooms))
            return say(turn, text, entities=[], answered_by="kiosk_announcements")
        return False

    def answer_which_person(turn: dict, session_id: str) -> bool:
        """"What other subjects does she teach?" after "DSA is taught by Dr A, Dr B, Dr C ...": voice-memory can't tell
        who "she" is. Ask which one, with a button per person (the question with their name filled in)."""
        if turn.get("parts") or str(turn.get("outcome", "")).startswith("task"):
            return False
        found = kb.directory.which_person(turn, last_people.get(session_id, []))
        if found is None:
            return False
        text, options = found
        return say(turn, text, outcome="clarification", options=options, answered_by="kiosk_which_person")

    def answer_from_position(turn: dict, origin_id: str | None) -> Position | None:
        """"Where am I?": say where the kiosk (or the place they told us they are at) is, from the map. Never a guess:
        the position is the kiosk's own, or the one the visitor named."""
        asked = f"{turn.get('transcript') or ''} {turn.get('question') or ''}"
        if not _WHERE_AM_I.search(asked) or str(turn.get("outcome", "")).startswith("task"):
            return None
        position = fmap.position(origin_id)
        text = position.text
        if origin_id is None:
            text += " Tell me where you would like to go and I will show you the way from here."
        else:
            text += " Tell me where you would like to go and I will show you the way from there."
        turn.update(answer=text, speech=text, audio_wav_base64=None,
                    outcome="answered", escalate=False, escalate_reason=None, options=[], ticket=None, room_ids=[],
                    answered_by="kiosk_position")
        return position

    def finish_turn(session_id: str, call, transcript_hint: str | None, chosen_option: bool,
                    at: str | None = None) -> TurnOut:
        start = time.perf_counter()
        try:
            response = call()
            response.raise_for_status()
            turn = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            round_trip = round((time.perf_counter() - start) * 1000, 1)
            log.append("error", session_id, where="voice-memory /turn", detail=type(exc).__name__,
                       question=transcript_hint, round_trip_ms=round_trip)
            turn = {"session_id": session_id, "transcript": transcript_hint or "", "question": transcript_hint or "",
                    "answer": SORRY, "speech": SORRY, "outcome": "error", "escalate": True,
                    "escalate_reason": "kiosk_upstream_error", "options": [], "room_ids": [], "latency_ms": {}}
            return TurnOut(turn=turn, routes=[], off_map_rooms=[])
        lang = turn.get("language") or "en"
        vm_answer = turn.get("answer")  # what voice-memory wrote: anything else in `answer` was written here, in English
        # where the visitor starts: what they told the receptionist ("from the lift"), else the sign they scanned
        start_place = fmap.origin_place((turn.get("origin") or {}).get("place_id")) or fmap.origin_place(at)
        origin_id = start_place.id if start_place else None
        position = answer_from_position(turn, origin_id)
        if (position is None and not answer_notices(turn) and not answer_free_room(turn, origin_id)
                and not answer_student(turn)
                and not answer_from_map(turn, origin_id) and not answer_which_person(turn, session_id)):
            turn["options"] = kb.directory.clarification_options(turn)
            turn["room_ids"] = list(dict.fromkeys([*(turn.get("room_ids") or []), *kb.directory.rooms_in_answer(turn)]))
        if lang != "en" and turn.get("answer") != vm_answer:  # a route, a facility, a notice: written here in English
            turn["answer"] = turn["speech"] = vm_translate([turn["answer"]], lang)[0]
            if turn.get("options"):
                turn["options"] = vm_translate(list(turn["options"]), lang)
            turn["audio_wav_base64"] = None
        if turn.get("outcome") == "handoff":  # "yes, call ...": email whoever was told, as the button does
            if turn.get("handoff_to") == "coordinator":
                notify_coordinator(session_id, ticket_id(turn.get("ticket")))
            elif reception_ctx() is None:  # the receptionist is on leave: no email to them
                notify_receptionist(session_id, ticket_id(turn.get("ticket")))
        remember(session_id, turn)
        if people := kb.directory.people_in_answer(turn):  # remembered for a "she" / "he" in the next question
            last_people[session_id] = people
            while len(last_people) > 500:  # visitors come and go: keep the most recent sessions only
                last_people.pop(next(iter(last_people)))
        routes, off_map = [], []
        for rid in turn["room_ids"]:
            if (r := fmap.route(rid, origin_id)) is not None:
                routes.append(dress(r))
            else:
                off_map.append(rid)
        notes = notices(turn, routes)
        routes, notes = localize_turn(turn, routes, notes, lang)
        round_trip = round((time.perf_counter() - start) * 1000, 1)
        if chosen_option:
            log.append("option_chosen", session_id, option=transcript_hint)
        in_dialogue = str(turn.get("outcome", "")).startswith("task")  # names, messages, contacts: never logged here
        log.append("turn", session_id, turn_id=turn.get("turn_id"),
                   question=_REQUEST_DIALOGUE if in_dialogue else turn.get("transcript"),
                   resolved_question=_REQUEST_DIALOGUE if in_dialogue else turn.get("question"),
                   outcome=turn.get("outcome"), intent=turn.get("intent"), origin=origin_id, language=lang,
                   handoff_to=turn.get("handoff_to"), reception_away=bool(turn.get("reception_away")),
                   escalate=turn.get("escalate"), escalate_reason=turn.get("escalate_reason"),
                   entities=turn.get("entities") or [], room_ids=turn.get("room_ids") or [],
                   route_shown=bool(routes), options_shown=len(turn.get("options") or []),
                   answered_by=turn.get("answered_by", "voice-memory"),
                   round_trip_ms=round_trip, upstream_total_ms=(turn.get("latency_ms") or {}).get("total"))
        return TurnOut(turn=turn, routes=routes, off_map_rooms=off_map, position=position, notices=notes)

    @app.get("/", include_in_schema=False)
    def kiosk_page() -> HTMLResponse:
        return page("kiosk.html")

    @app.get("/dashboard", include_in_schema=False)
    def dashboard_page() -> HTMLResponse:
        return page("dashboard.html")

    @app.get("/go", include_in_schema=False)
    def phone_page() -> HTMLResponse:
        return page("go.html")

    @app.get("/qr", include_in_schema=False)
    def qr_page() -> HTMLResponse:
        return page("qr.html")

    @app.get("/admin", include_in_schema=False)
    def admin_page() -> HTMLResponse:
        return page("admin.html")

    @app.get("/faculty", include_in_schema=False)
    def faculty_page() -> HTMLResponse:
        return page("faculty.html")

    @app.get("/api/announcements")
    def announcements() -> list[dict]:
        now = datetime.now()
        out = [{"id": a.id, "text": a.text, "audience": a.audience, "created_at": a.created_at, "kind": "announcement"}
               for a in store.announcements_now(now.date())]
        for cid, s in store.leave_now(now):  # the reason (the status note) is not shown: it may be personal
            if cid not in kb.directory.display:
                continue
            if s.until.date() != now.date():
                when = "until " + s.until.strftime("%a %d %b").replace(" 0", " ")
            elif (s.until.hour, s.until.minute) == (23, 59):
                when = "today"
            else:
                when = "until " + s.until.strftime("%I:%M %p").lstrip("0").replace(":00", "").lower() + " today"
            out.append({"id": f"leave:{cid}:{s.until:%Y%m%d%H%M}", "audience": None, "created_at": s.set_at,
                        "kind": "leave", "text": f"{kb.directory.display[cid]} is on leave {when}."})
        return out

    app.include_router(create_admin_router(store=store, settings=settings, kb=kb, fmap=fmap,
                                           refresh_kiosk=refresh_kb, rag_transport=rag_transport, mailer=mailer))

    @app.get("/api/config")
    def config() -> dict:
        return {"kiosk_id": settings.kiosk.id, "idle_reset_s": settings.kiosk.idle_reset_s,
                "speak": settings.kiosk.speak, "map_verified": fmap.verified, "public_url": public_url(),
                "wake": settings.kiosk.wake.model_dump()}

    def public_url() -> str | None:
        """Where phones reach this server: kiosk.public_url when set; otherwise, when the server listens on the
        network (api.host 0.0.0.0), this computer's Wi-Fi address; otherwise None (only the kiosk can reach it)."""
        if settings.kiosk.public_url:
            return settings.kiosk.public_url.rstrip("/")
        if settings.api.host in ("0.0.0.0", "::") and (ip := lan_address()):
            return f"http://{ip}:{settings.api.port}"
        return None

    @app.get("/api/greeting")
    def greeting_info() -> dict:
        has_audio = settings.kiosk.speak and greeting.wav() is not None
        return {"text": greeting.text, "audio_url": "/api/greeting.wav" if has_audio else None}

    @app.get("/api/greeting.wav", include_in_schema=False)
    def greeting_audio() -> Response:
        if not settings.kiosk.speak or (data := greeting.wav()) is None:
            raise HTTPException(status_code=404, detail="no greeting audio: the browser speaks the greeting")
        return Response(data, media_type="audio/wav", headers={"Cache-Control": "no-cache"})

    @app.get("/api/speak", include_in_schema=False)
    def speak(text: str = Query(min_length=1, max_length=600), lang: str = Query(default="en", max_length=3)) -> Response:
        """A navigation step, spoken with the same voice as the answers (the walkthrough reads each step aloud). In
        Hindi, Kannada, Malayalam, Telugu or Tamil the voice comes from voice-memory; with no voice for that language
        the screen's own text is read by the browser."""
        if lang != "en":
            try:
                r = http().post("/speak", json={"text": text, "language": lang}, timeout=120)
                if r.status_code == 200:
                    return Response(r.content, media_type="audio/wav", headers={"Cache-Control": "max-age=3600"})
            except httpx.HTTPError:
                pass
            raise HTTPException(status_code=404, detail="no voice for this language: the browser speaks instead")
        if (data := voice.wav(text)) is None:
            raise HTTPException(status_code=404, detail="no kiosk voice: the browser speaks instead")
        return Response(data, media_type="audio/wav", headers={"Cache-Control": "max-age=3600"})

    notice_cache: dict[tuple, tuple[float, dict]] = {}

    @app.get("/api/reception")
    def reception_notice(lang: str = Query(default="en", max_length=3)) -> dict:
        """Is the receptionist away? If so the notice, in the visitor's language, and who to meet instead (with a route
        when that person's room is on the map). Shown on the welcome screen so visitors know before they ask."""
        ctx = reception_ctx()
        if ctx is None:
            return {"away": False}
        key = (json.dumps(ctx, sort_keys=True), lang)
        hit = notice_cache.get(key)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        out: dict = {"away": True, "reason": ctx["reason"], "back": ctx.get("back"), "language": lang, "coordinator": None}
        try:
            r = http().post("/reception/notice", json={"reception": ctx, "language": lang}, timeout=90)
            r.raise_for_status()
            out["text"], out["speech"] = r.json()["text"], r.json().get("speech", "")
        except (httpx.HTTPError, ValueError, KeyError):  # voice-memory is down: the notice in English
            out["text"] = out["speech"] = reception_mod.away_text(ctx)
        c = ctx.get("coordinator")
        if c:
            out["coordinator"] = {"name": c["name"], "room": c.get("room"), "programme": c.get("programme")}
            if c.get("room") and (route := fmap.route(f"room:{c['room'].casefold()}")) is not None:
                out["coordinator"]["route_to"] = route.place_id
        notice_cache[key] = (time.time(), out)
        return out

    @app.post("/api/translate")
    def translate(body: TranslateIn) -> dict:
        """An answer already on screen, in another language: the visitor tapped a different language button."""
        return {"text": vm_translate([body.text], body.language)[0], "language": body.language}

    @app.get("/api/languages")
    def languages() -> dict:
        try:
            return http().get("/languages", timeout=10).json()
        except (httpx.HTTPError, ValueError):
            return {"enabled": False, "languages": [{"code": "en", "name": "English", "native": "English", "bcp47": "en-IN"}]}

    @app.post("/api/turn", response_model=TurnOut)
    def turn(body: TurnIn) -> TurnOut:
        # speak: False. The text comes back without waiting for the voice (seconds per sentence on this PC); the
        # screen then fetches the voice sentence by sentence from /api/speak, so it starts after the first one.
        payload = {"session_id": body.session_id, "text": body.text, "speak": False, "language": body.language,
                   "reception": reception_ctx()}
        payload = {k: v for k, v in payload.items() if v is not None}  # unset: the wire is exactly what it was before
        return finish_turn(body.session_id, lambda: http().post("/turn", json=payload), body.text, body.chosen_option,
                           body.at)

    @app.post("/api/turn/audio", response_model=TurnOut)
    async def turn_audio(session_id: str = Form(..., min_length=1), audio: UploadFile = File(...),
                         at: str | None = Form(None), language: str | None = Form(None)) -> TurnOut:
        data = await audio.read()
        files = {"audio": ("speech.wav", data, "audio/wav")}
        form = {"session_id": session_id, "speak": "false"}  # the voice comes from /api/speak, as for /api/turn
        if language:
            form["language"] = language
        if (ctx := reception_ctx()) is not None:
            form["reception"] = json.dumps(ctx)
        return finish_turn(session_id, lambda: http().post("/turn/audio", data=form, files=files), None, False, at)

    @app.post("/api/receptionist")
    def receptionist(body: SessionIn) -> dict:
        """"Talk to the receptionist". With the receptionist at the desk they are emailed; while they are away the
        visitor is told so (in their language) and sent to the programme coordinator, who is emailed instead."""
        log.append("receptionist_button", body.session_id)
        ctx = reception_ctx()
        lang = body.language or "en"
        try:
            payload = {"session_id": body.session_id, "language": body.language}
            if ctx is not None:
                payload["reception"] = ctx
            response = http().post("/receptionist", json=payload)
            response.raise_for_status()
            out = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            log.append("error", body.session_id, where="voice-memory /receptionist", detail=type(exc).__name__)
            out = {"status": "kiosk_upstream_error",
                   "message": "Please walk over to the receptionist at the desk; they will help you."}
            if ctx is not None and ctx.get("coordinator"):
                c = ctx["coordinator"]
                out["message"] = (f"The receptionist is away. You can meet {c['name']}, the programme coordinator"
                                  f"{' in room ' + c['room'] if c.get('room') else ''}.")
        if out.get("handoff_to") == "coordinator":
            name = notify_coordinator(body.session_id, ticket_id(out))
            out["notified"] = name
            if room := out.get("room_id"):
                route = fmap.route(room)
                if route is not None:
                    route = dress(route)
                    route = localize_turn({}, [route], [], lang)[0][0]
                    out["route"] = route.model_dump()
        elif ctx is None:
            name = notify_receptionist(body.session_id, ticket_id(out))
            if name:
                english = (f"I've sent a message to {name}, the receptionist, who will come to help you. "
                           "Please wait here, or walk over to the desk.")
                out["message"] = vm_translate([english], lang)[0] if lang != "en" else english
                out["notified"] = name
        return out

    @app.post("/api/session/reset")
    def reset(body: SessionIn) -> dict:
        log.append("session_reset", body.session_id)
        last_people.pop(body.session_id, None)
        history.pop(body.session_id, None)
        try:
            http().post("/session/reset", json={"session_id": body.session_id}).raise_for_status()
        except httpx.HTTPError:
            pass  # a new session id is used anyway, so the old memory is never consulted again
        return {"status": "reset"}

    def origin_or_404(start_id: str | None):
        if (origin := fmap.origin(start_id)) is None:
            raise HTTPException(status_code=404, detail=f"unknown start {start_id!r}: use kiosk or one of "
                                f"{', '.join(fmap.starts)}")
        return origin

    @app.get("/api/map")
    def floor_map(start_id: str | None = Query(default=None, alias="from")) -> dict:
        origin = origin_or_404(start_id)
        start = fmap.nodes[origin.node]
        starts = [{"id": "kiosk", "name": fmap.start_name}] + [{"id": k, "name": s.name} for k, s in fmap.starts.items()]
        return {**fmap.model_dump(include={"verified", "verified_by", "floor", "viewbox", "corridor", "places"}),
                "start_point": [start.x, start.y], "start_id": (start_id or "kiosk").casefold(),
                "start_name": origin.name, "starts": starts}

    @app.get("/api/position", response_model=Position)
    def position(at: str | None = Query(default=None)) -> Position:
        """Where the kiosk is (no ``at``) or where a place on the map is, for a sign's QR code."""
        if at and fmap.origin_place(at) is None:
            raise HTTPException(status_code=404, detail=f"{at} is not a place a visitor can start from on the {fmap.floor} map")
        return fmap.position(at)

    @app.get("/api/route/{place_id}", response_model=Route)
    def route(place_id: str, start_id: str | None = Query(default=None, alias="from")) -> Route:
        origin_or_404(start_id)
        if (r := fmap.route(place_id, start_id)) is None:
            raise HTTPException(status_code=404, detail=f"{place_id} is not on the {fmap.floor} map")
        return dress(r)

    @app.get("/api/nearest/{what}", response_model=Route)
    def nearest(what: str, start_id: str | None = Query(default=None, alias="from")) -> Route:
        origin_or_404(start_id)
        if what.casefold() not in NEAREST:
            raise HTTPException(status_code=404, detail=f"nearest what? one of {', '.join(NEAREST)}")
        if (r := fmap.nearest(what, start_id)) is None:
            raise HTTPException(status_code=404, detail=f"no {what} on the {fmap.floor} map")
        return dress(r)

    @app.get("/api/places", response_model=list[PlaceSummary])
    def places() -> list[PlaceSummary]:
        return kb.book.summaries()

    @app.get("/api/place/{place_id}", response_model=PlaceCard)
    def place_card(place_id: str) -> PlaceCard:
        if (card := kb.book.card(place_id)) is None:
            raise HTTPException(status_code=404, detail=f"{place_id} is not on the {fmap.floor} map")
        return card

    @app.post("/api/feedback")
    def feedback(body: FeedbackIn) -> dict:
        log.append("feedback", body.session_id, turn_id=body.turn_id, helpful=body.helpful)
        return {"status": "thanks"}

    @app.get("/api/analytics", response_model=Dashboard)
    def analytics(days: float | None = Query(default=None, gt=0)) -> Dashboard:
        logs = settings.logs
        d = load_and_compute(logs.rag_queries, logs.voice_turns, logs.ui_events, days=days)
        for dest in d.top_destinations:  # a person's name and 8th-floor office, for the dashboard list and map
            if name := kb.directory.display.get(dest["id"]):
                dest["name"] = name
            if room := kb.directory.rooms.get(dest["id"]):
                dest["room"] = f"room:{room.casefold()}"
        return d

    @app.get("/api/health")
    def health() -> dict:
        out = {"status": "ok", "map_places": len(fmap.places), "map_verified": fmap.verified, "voice_memory": None}
        try:
            out["voice_memory"] = http().get("/health", timeout=5).json()
        except (httpx.HTTPError, ValueError) as exc:
            out["voice_memory"] = f"unreachable: {type(exc).__name__}"
        return out

    return app


def main() -> None:
    import uvicorn

    cfg = get_settings().api
    uvicorn.run(create_app(), host=cfg.host, port=cfg.port)
