"""The admin dashboard's API, under ``/api/admin`` (the page is ``/admin``). Every call needs a signed-in account
(an HttpOnly session cookie); most need the ``admin`` role, and a ``faculty`` account can set only its own status.

The very first admin account is created from the kiosk computer itself (``/admin`` on 127.0.0.1 offers it while
there are no accounts). Forgotten password? "Forgot password?" on the sign-in page, again only on the kiosk computer
itself (from anywhere else it is refused), or ``python -m kiosk_ui.admin_api reset-password <username>`` there.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from kiosk_ui.admin_store import (STATUS_LABELS, Absence, AdminStore, Announcement, Audience, Closure, CoordinatorEntry,
                                   FacultyStatus, InfoEdit, LostItem, Receptionist, ReceptionStatus, Role, RoomBooking,
                                   RoomOpening, User)
from kiosk_ui.reception import coordinator_room
from kiosk_ui.notices import DEFAULT_COLLECT, audiences, floor_classes
from kiosk_ui.timetable import Timetables

COOKIE = "kiosk_admin"
LOCAL = {"127.0.0.1", "::1", "localhost", "testclient"}  # "testclient": FastAPI's TestClient
MAX_XLSX = 15 * 1024 * 1024
MAX_PHOTO = 6 * 1024 * 1024
_PHOTO_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}


class ReceptionIn(BaseModel):
    """The receptionist is away (``away: true``) or back (``away: false``)."""
    away: bool
    reason: Literal["leave", "unavailable"] = "leave"
    starts: date | None = None
    until: date | None = None
    note: str | None = Field(default=None, max_length=200)


class CoordinatorIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    programme: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=200)
    faculty_id: str | None = None
    room: str | None = Field(default=None, max_length=12)


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class LocalReset(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=200)


class NewUser(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    name: str = Field(default="", max_length=100)
    password: str = Field(min_length=8, max_length=200)
    role: Role = "admin"
    faculty_id: str | None = None


class Password(BaseModel):
    password: str = Field(min_length=8, max_length=200)
    current: str | None = None


class StatusIn(BaseModel):
    state: str
    until_date: date
    until_time: time | None = None  # None: until the end of that day
    note: str | None = Field(default=None, max_length=200)


class AnnouncementIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    starts: date | None = None
    ends: date | None = None
    audience: str | None = Field(default=None, max_length=40)  # a class or programme from GET /classes; None: everyone


class LostItemIn(BaseModel):
    item: str = Field(min_length=1, max_length=120)
    found_at: str | None = Field(default=None, max_length=120)
    found_on: date | None = None  # default: today
    collect_from: str | None = Field(default=None, max_length=120)  # default: the receptionist at the desk


class ClaimedIn(BaseModel):
    claimed: bool


class OpeningIn(BaseModel):
    room: str = Field(min_length=1, max_length=10)
    day: date
    start: time
    end: time
    audience: Audience = "anyone"
    note: str | None = Field(default=None, max_length=200)


class ClosureIn(BaseModel):
    reason: str = Field(min_length=1, max_length=200)
    until: date | None = None


class BookingIn(BaseModel):
    room: str = Field(min_length=1, max_length=10)
    day: date
    start: time
    end: time
    purpose: str | None = Field(default=None, max_length=120)


class AbsenceIn(BaseModel):
    regs: list[str] = Field(min_length=1, max_length=200)  # register numbers
    start: date
    end: date | None = None  # None: that day only
    note: str | None = Field(default=None, max_length=120)


class PublishIn(BaseModel):
    pending: str
    note: str | None = Field(default=None, max_length=200)


class VersionIn(BaseModel):
    version: str


def _clean(text: str | None) -> str | None:
    text = " ".join((text or "").split())
    return text or None


def create_admin_router(*, store: AdminStore, settings, kb, fmap, refresh_kiosk: Callable[[], None],
                        rag_transport: httpx.BaseTransport | None = None, mailer=None) -> APIRouter:
    """kb: the server's live faculty directory (``kb.directory``); refresh_kiosk: re-read faculty.json after
    rag-core rebuilt it."""
    router = APIRouter(prefix="/api/admin", include_in_schema=False)
    photos = settings.admin.data_dir / "photos"  # uploads stay with the admin data (not in git); served at /photos/

    def reload_rag() -> None:
        with httpx.Client(base_url=settings.admin.rag_url, timeout=settings.admin.reload_timeout_s,
                          transport=rag_transport) as client:
            try:
                r = client.post("/reload-kb")
            except httpx.HTTPError as exc:
                raise RuntimeError(f"rag-core isn't reachable at {settings.admin.rag_url} "
                                   f"({type(exc).__name__}). Start rag-core and try again.") from exc
            if r.status_code != 200:
                detail = r.json().get("detail") if r.headers.get("content-type", "").startswith("application/json") else r.text
                raise RuntimeError(f"rag-core couldn't load this timetable: {detail}")
        refresh_kiosk()

    timetables = Timetables(store, settings.admin.timetable_file, reload_rag)

    # ---------- who is asking ----------
    def current_user(request: Request) -> User:
        user = store.session_user(request.cookies.get(COOKIE))
        if user is None:
            raise HTTPException(status_code=401, detail="Please sign in.")
        return user

    def admin_only(user: User = Depends(current_user)) -> User:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Only the department office (an admin account) can do this.")
        return user

    def me(user: User) -> dict:
        return {"username": user.username, "name": user.name, "role": user.role, "faculty_id": user.faculty_id}

    # ---------- signing in ----------
    @router.get("/setup")
    def setup_needed(request: Request) -> dict:
        return {"needs_setup": not store.users, "local": (request.client.host if request.client else "") in LOCAL}

    @router.post("/setup")
    def setup(body: NewUser, request: Request, response: Response) -> dict:
        if store.users:
            raise HTTPException(status_code=409, detail="The first account already exists: please sign in.")
        if (request.client.host if request.client else "") not in LOCAL:
            raise HTTPException(status_code=403, detail="Create the first account on the kiosk computer itself.")
        try:
            user = store.add_user(body.username, body.name, body.password, "admin")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.log(user.username, "created the first admin account")
        return login(Login(username=body.username, password=body.password), response)

    @router.post("/reset-local")
    def reset_local(body: LocalReset, request: Request) -> dict:
        """Forgotten password: a new one, set on the kiosk computer itself (like the first account). From any other
        computer this is refused: there, an admin sets a new password from the Accounts tab."""
        if (request.client.host if request.client else "") not in LOCAL:
            raise HTTPException(status_code=403, detail="Reset a password on the kiosk computer itself, "
                                "or ask the department office to set a new one for you.")
        username = body.username.strip().casefold()
        if username not in store.users:
            raise HTTPException(status_code=404, detail="There's no account with that username.")
        store.set_password(username, body.password)
        store.unlock(username)
        store.log(username, "reset their password on the kiosk computer")
        return {"status": "changed"}

    @router.post("/login")
    def login(body: Login, response: Response) -> dict:
        try:
            token = store.sign_in(body.username, body.password)
        except PermissionError as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from exc
        if token is None:
            raise HTTPException(status_code=401, detail="That username and password don't match.")
        response.set_cookie(COOKIE, token, httponly=True, samesite="strict", max_age=8 * 3600, path="/")
        user = store.session_user(token)
        store.log(user.username, "signed in")
        return me(user)

    @router.post("/logout")
    def logout(request: Request, response: Response) -> dict:
        store.sign_out(request.cookies.get(COOKIE))
        response.delete_cookie(COOKIE, path="/")
        return {"status": "signed out"}

    @router.get("/me")
    def whoami(user: User = Depends(current_user)) -> dict:
        return me(user)

    @router.post("/me/password")
    def own_password(body: Password, user: User = Depends(current_user)) -> dict:
        if not body.current or not store.check_password(user.username, body.current):
            raise HTTPException(status_code=401, detail="Your current password isn't right.")
        store.set_password(user.username, body.password)
        store.log(user.username, "changed their password")
        return {"status": "changed: please sign in again"}

    # ---------- accounts ----------
    @router.get("/users")
    def users(_: User = Depends(admin_only)) -> list[dict]:
        return [{"username": u.username, "name": u.name, "role": u.role, "faculty_id": u.faculty_id,
                 "faculty_name": kb.directory.display.get(u.faculty_id or "")} for u in store.users.values()]

    @router.post("/users")
    def add_user(body: NewUser, user: User = Depends(admin_only)) -> dict:
        if body.role == "faculty" and body.faculty_id not in kb.directory.display:
            raise HTTPException(status_code=422, detail="Pick the faculty member this account belongs to.")
        try:
            new = store.add_user(body.username, body.name, body.password, body.role, body.faculty_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        store.log(user.username, "added an account", f"{new.username} ({new.role})")
        return {"username": new.username}

    @router.post("/users/{username}/password")
    def reset_password(username: str, body: Password, user: User = Depends(admin_only)) -> dict:
        if username not in store.users:
            raise HTTPException(status_code=404, detail="No such account.")
        store.set_password(username, body.password)
        store.log(user.username, "set a new password", username)
        return {"status": "changed"}

    @router.delete("/users/{username}")
    def remove_user(username: str, user: User = Depends(admin_only)) -> dict:
        if username not in store.users:
            raise HTTPException(status_code=404, detail="No such account.")
        try:
            store.remove_user(username)
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        store.log(user.username, "removed an account", username)
        return {"status": "removed"}

    # ---------- faculty status ----------
    @router.get("/faculty")
    def faculty(user: User = Depends(current_user)) -> list[dict]:
        now = datetime.now()
        ids = sorted(kb.directory.display, key=lambda c: kb.directory.names[c])
        if user.role == "faculty":
            ids = [c for c in ids if c == user.faculty_id]
        out = []
        for cid in ids:
            s = store.state.faculty_status.get(cid)
            active = s is not None and s.active(now)
            out.append({"id": cid, "name": kb.directory.display[cid], "room": kb.directory.rooms.get(cid),
                        "status": store.status_now(cid, now), "state": s.state if active else None,
                        "timetable_now": kb.directory.status(cid, now),
                        "next_consultation": kb.directory.next_consultation(cid, now)})
        return out

    @router.put("/faculty/{cid}/status")
    def set_status(cid: str, body: StatusIn, user: User = Depends(current_user)) -> dict:
        if user.role != "admin" and user.faculty_id != cid:
            raise HTTPException(status_code=403, detail="You can set only your own status.")
        if cid not in kb.directory.display:
            raise HTTPException(status_code=404, detail="No such faculty member.")
        if body.state not in STATUS_LABELS:
            raise HTTPException(status_code=422, detail=f"state is one of {', '.join(STATUS_LABELS)}")
        until = datetime.combine(body.until_date, body.until_time or time(23, 59))
        if until <= datetime.now():
            raise HTTPException(status_code=422, detail="That time has already passed.")
        store.state.faculty_status[cid] = FacultyStatus(state=body.state, note=_clean(body.note), until=until,
                                                        set_by=user.username, set_at=_utc())
        store.save()
        store.log(user.username, "set a faculty status",
                  f"{kb.directory.display[cid]}: {STATUS_LABELS[body.state]} until {until:%Y-%m-%d %H:%M}")
        return {"status": store.status_now(cid, datetime.now())}

    @router.delete("/faculty/{cid}/status")
    def clear_status(cid: str, user: User = Depends(current_user)) -> dict:
        if user.role != "admin" and user.faculty_id != cid:
            raise HTTPException(status_code=403, detail="You can set only your own status.")
        if store.state.faculty_status.pop(cid, None) is not None:
            store.save()
            store.log(user.username, "cleared a faculty status", kb.directory.display.get(cid, cid))
        return {"status": None}

    # ---------- announcements ----------
    @router.get("/announcements")
    def announcements(_: User = Depends(admin_only)) -> list[Announcement]:
        return sorted(store.state.announcements, key=lambda a: (a.starts, a.created_at), reverse=True)

    @router.get("/classes")
    def classes(_: User = Depends(admin_only)) -> dict:
        """Who an announcement can be for, and the classrooms the office can open: from the timetable's Rooms sheet."""
        return {"audiences": audiences(floor_classes(kb.rooms.rooms)),
                "rooms": [{"number": r.number, "name": r.name} for r in kb.rooms.rooms]}

    @router.post("/announcements")
    def add_announcement(body: AnnouncementIn, user: User = Depends(admin_only)) -> Announcement:
        starts = body.starts or date.today()
        if body.ends and body.ends < starts:
            raise HTTPException(status_code=422, detail="It ends before it starts.")
        audience = _clean(body.audience)
        if audience is not None:
            known = {a.casefold(): a for a in audiences(floor_classes(kb.rooms.rooms))}
            if audience.casefold() not in known:
                raise HTTPException(status_code=422, detail=f"{audience} isn't a class on this floor.")
            audience = known[audience.casefold()]
        a = Announcement(id=uuid.uuid4().hex[:10], text=" ".join(body.text.split()), starts=starts, ends=body.ends,
                         audience=audience, created_by=user.username, created_at=_utc())
        store.state.announcements.append(a)
        store.save()
        store.log(user.username, "added an announcement", f"{audience}: {a.text}" if audience else a.text)
        return a

    @router.delete("/announcements/{aid}")
    def remove_announcement(aid: str, user: User = Depends(admin_only)) -> dict:
        before = len(store.state.announcements)
        gone = [a for a in store.state.announcements if a.id == aid]
        store.state.announcements = [a for a in store.state.announcements if a.id != aid]
        if len(store.state.announcements) == before:
            raise HTTPException(status_code=404, detail="No such announcement.")
        store.save()
        store.log(user.username, "removed an announcement", gone[0].text)
        return {"status": "removed"}

    # ---------- lost and found ----------
    def item_or_404(iid: str) -> LostItem:
        if (item := next((i for i in store.state.lost_found if i.id == iid), None)) is None:
            raise HTTPException(status_code=404, detail="No such item.")
        return item

    @router.get("/lost-found")
    def lost_found(_: User = Depends(admin_only)) -> list[LostItem]:
        newest = sorted(store.state.lost_found, key=lambda i: (i.found_on, i.created_at), reverse=True)
        return sorted(newest, key=lambda i: i.claimed_on is not None)  # waiting to be collected first

    @router.post("/lost-found")
    def add_lost(body: LostItemIn, user: User = Depends(admin_only)) -> LostItem:
        found_on = body.found_on or date.today()
        if found_on > date.today():
            raise HTTPException(status_code=422, detail="That date is in the future.")
        item = LostItem(id=uuid.uuid4().hex[:10], item=" ".join(body.item.split()), found_at=_clean(body.found_at),
                        found_on=found_on, collect_from=_clean(body.collect_from) or DEFAULT_COLLECT,
                        created_by=user.username, created_at=_utc())
        store.state.lost_found.append(item)
        store.save()
        store.log(user.username, "listed a lost item", item.item)
        return item

    @router.put("/lost-found/{iid}/claimed")
    def claim_lost(iid: str, body: ClaimedIn, user: User = Depends(admin_only)) -> LostItem:
        item = item_or_404(iid)
        item.claimed_on = date.today() if body.claimed else None
        store.save()
        store.log(user.username, "marked a lost item collected" if body.claimed else "marked a lost item not collected",
                  item.item)
        return item

    @router.delete("/lost-found/{iid}")
    def remove_lost(iid: str, user: User = Depends(admin_only)) -> dict:
        item = item_or_404(iid)
        store.state.lost_found = [i for i in store.state.lost_found if i.id != iid]
        store.save()
        store.log(user.username, "removed a lost item", item.item)
        return {"status": "removed"}

    # ---------- classrooms opened for use ----------
    @router.get("/room-openings")
    def room_openings(_: User = Depends(admin_only)) -> list[RoomOpening]:
        return sorted(store.state.room_openings, key=lambda o: (o.day, o.start, o.room), reverse=True)

    @router.post("/room-openings")
    def open_room(body: OpeningIn, user: User = Depends(admin_only)) -> RoomOpening:
        rooms = {r.number.casefold(): r.number for r in kb.rooms.rooms}
        number = body.room.strip().casefold().removeprefix("room").strip()
        if number not in rooms:
            raise HTTPException(status_code=422, detail=f"Room {body.room} isn't a classroom or lab on this floor.")
        if body.end <= body.start:
            raise HTTPException(status_code=422, detail="It ends before it starts.")
        if datetime.combine(body.day, body.end) <= datetime.now():
            raise HTTPException(status_code=422, detail="That time has already passed.")
        o = RoomOpening(id=uuid.uuid4().hex[:10], room=rooms[number], day=body.day, start=body.start.strftime("%H:%M"),
                        end=body.end.strftime("%H:%M"), audience=body.audience, note=_clean(body.note),
                        set_by=user.username, set_at=_utc())
        store.state.room_openings.append(o)
        store.save()
        store.log(user.username, "opened a classroom for use",
                  f"{o.room} on {o.day} {o.start}-{o.end} for {o.audience}")
        return o

    @router.delete("/room-openings/{oid}")
    def remove_opening(oid: str, user: User = Depends(admin_only)) -> dict:
        gone = [o for o in store.state.room_openings if o.id == oid]
        if not gone:
            raise HTTPException(status_code=404, detail="No such opening.")
        store.state.room_openings = [o for o in store.state.room_openings if o.id != oid]
        store.save()
        store.log(user.username, "cancelled a classroom opening", f"{gone[0].room} on {gone[0].day}")
        return {"status": "removed"}

    # ---------- the faculty dashboard: classrooms through the day, and faculty bookings ----------
    def hm(t: time) -> str:
        return t.strftime("%H:%M")

    def booker_name(user: User) -> str:
        return kb.directory.display.get(user.faculty_id or "", user.name)

    @router.get("/my-day")
    def my_day(user: User = Depends(current_user)) -> dict:
        """The signed-in person, their timetable today and their status (a faculty account), for the faculty page."""
        now = datetime.now()
        cid = user.faculty_id
        classes = sorted((c for c in kb.directory.classes.get(cid or "", []) if c["day"] == now.strftime("%A")),
                         key=lambda c: c["start"])
        return {"name": booker_name(user), "role": user.role, "faculty_id": cid, "classes": classes,
                "status": store.status_now(cid, now) if cid else None, "today": now.date().isoformat(),
                "now": now.strftime("%H:%M")}

    @router.get("/rooms/day")
    def rooms_day(day: date | None = None, _: User = Depends(current_user)) -> dict:
        """Every classroom and lab through one day: timetabled classes, faculty bookings, the office's openings and
        closures. The faculty dashboard draws it as a timeline and polls it for changes."""
        day = day or date.today()
        weekday = day.strftime("%A")
        rooms = []
        for r in kb.rooms.rooms:
            items = [{"kind": "class", "start": a, "end": b, "label": who} for a, b, who in kb.rooms.day_sessions(r, weekday)]
            items += [{"kind": "booking", "start": b.start, "end": b.end, "label": b.purpose or "Booked", "by": b.by_name,
                       "id": b.id, "by_user": b.by_user} for b in store.bookings_on(r.number, day)]
            items += [{"kind": "opened", "start": o.start, "end": o.end, "label": f"Opened by the office for {o.audience}",
                       "note": o.note} for o in store.state.room_openings if o.room == r.number and o.day == day]
            c = store.closure_now(r.id, day)
            rooms.append({"number": r.number, "name": r.name, "lab": r.lab, "items": sorted(items, key=lambda i: i["start"]),
                          "closed": c.reason if c else None})
        return {"day": day.isoformat(), "weekday": weekday, "rooms": rooms,
                "now": datetime.now().strftime("%H:%M") if day == date.today() else None}

    @router.get("/room-bookings")
    def room_bookings(_: User = Depends(current_user)) -> list[RoomBooking]:
        """Today's and later bookings, newest first: the faculty dashboard's "updates"."""
        today = date.today()
        return sorted((b for b in store.state.room_bookings if b.day >= today), key=lambda b: b.created_at, reverse=True)

    @router.post("/room-bookings")
    def book_room(body: BookingIn, user: User = Depends(current_user)) -> RoomBooking:
        rooms = {r.number.casefold(): r for r in kb.rooms.rooms}
        room = rooms.get(body.room.strip().casefold().removeprefix("room").strip())
        if room is None:
            raise HTTPException(status_code=422, detail=f"Room {body.room} isn't a classroom or lab on this floor.")
        start, end = hm(body.start), hm(body.end)
        if end <= start:
            raise HTTPException(status_code=422, detail="It ends before it starts.")
        if datetime.combine(body.day, body.end) <= datetime.now():
            raise HTTPException(status_code=422, detail="That time has already passed.")
        if (c := store.closure_now(room.id, body.day)) is not None:
            raise HTTPException(status_code=409, detail=f"Room {room.number} is closed: {c.reason}.")
        for b in store.bookings_on(room.number, body.day):
            if b.overlaps(body.day, start, end):
                raise HTTPException(status_code=409, detail=f"{b.by_name} has already booked room {room.number} "
                                                            f"from {b.start} to {b.end}.")
        openings = [o for o in store.state.room_openings if o.room == room.number and o.day == body.day]
        for a, b, who in kb.rooms.day_sessions(room, body.day.strftime("%A")):
            lo, hi = max(a, start), min(b, end)
            if lo < hi and not any(o.start <= lo and hi <= o.end for o in openings):
                raise HTTPException(status_code=409, detail=f"The timetable has {who} in room {room.number} from {a} to "
                                                            f"{b}. Pick a free time, or ask the office to open the room.")
        booking = RoomBooking(id=uuid.uuid4().hex[:10], room=room.number, day=body.day, start=start, end=end,
                              purpose=_clean(body.purpose), faculty_id=user.faculty_id, by_user=user.username,
                              by_name=booker_name(user), created_at=_utc())
        store.state.room_bookings.append(booking)
        store.save()
        store.log(user.username, "booked a classroom", f"{booking.room} on {booking.day} {start}-{end}")
        return booking

    @router.delete("/room-bookings/{bid}")
    def cancel_booking(bid: str, user: User = Depends(current_user)) -> dict:
        found = next((b for b in store.state.room_bookings if b.id == bid), None)
        if found is None:
            raise HTTPException(status_code=404, detail="No such booking.")
        if user.role != "admin" and found.by_user != user.username:
            raise HTTPException(status_code=403, detail="You can cancel only your own bookings.")
        store.state.room_bookings = [b for b in store.state.room_bookings if b.id != bid]
        store.save()
        store.log(user.username, "cancelled a classroom booking", f"{found.room} on {found.day} {found.start}-{found.end}")
        return {"status": "cancelled"}

    # ---------- the receptionist: who "Call the receptionist" emails ----------
    @router.get("/receptionist")
    def receptionist(_: User = Depends(admin_only)) -> dict:
        r = store.state.receptionist
        return {"contact": r.model_dump() if r else None, "mail_ready": bool(mailer and mailer.ready()),
                "mail": mailer.recent(30) if mailer else []}

    @router.put("/receptionist")
    def set_receptionist(body: Receptionist, user: User = Depends(admin_only)) -> dict:
        store.state.receptionist = Receptionist(name=" ".join(body.name.split()), email=body.email.strip())
        store.save()
        store.log(user.username, "set the receptionist's contact", store.state.receptionist.name)
        return {"status": "saved"}

    @router.post("/receptionist/test")
    def test_receptionist(user: User = Depends(admin_only)) -> dict:
        r = store.state.receptionist
        if r is None:
            raise HTTPException(status_code=409, detail="Save the receptionist's name and email first.")
        if mailer is None:
            raise HTTPException(status_code=503, detail="Email isn't available on this kiosk.")
        mid = mailer.send_later(r.name, r.email, "Test from the 8th floor kiosk",
                                f"Hello {r.name},\n\nThis is a test from the 8th Floor AI Receptionist, sent by "
                                f"{user.name or user.username} from the admin page. When a visitor asks for help at "
                                "the kiosk, you will get an email like this one with their questions.\n\n"
                                "Sent automatically by the 8th Floor AI Receptionist. Replies to this email are not read.",
                                "test")
        return {"status": "queued", "id": mid}

    # ---------- the receptionist's availability, and the programme coordinator who covers for them ----------
    def coordinator_view(c: CoordinatorEntry) -> dict:
        person = kb.directory.display.get(c.faculty_id or "")
        return {**c.model_dump(), "room_resolved": coordinator_room(c, kb.directory), "linked_to": person}

    @router.get("/reception")
    def reception_state(_: User = Depends(admin_only)) -> dict:
        today = date.today()
        r = store.state.reception
        return {
            "status": r.model_dump(mode="json") if r else None,
            "away_now": bool(r and r.away(today)),
            "back_on": r.back_on().isoformat() if r and r.back_on() else None,
            "coordinators": [coordinator_view(c) for c in store.state.coordinators],
            "faculty": sorted(({"id": k, "name": v} for k, v in kb.directory.display.items()), key=lambda x: x["name"]),
            "mail_ready": bool(mailer and mailer.ready()),
        }

    @router.put("/reception")
    def set_reception(body: ReceptionIn, user: User = Depends(admin_only)) -> dict:
        if not body.away:
            store.state.reception = None
            store.save()
            store.log(user.username, "marked the receptionist as back at the desk")
            return {"status": "available"}
        if body.starts and body.until and body.until < body.starts:
            raise HTTPException(status_code=422, detail="The last day away can't be before the first day.")
        if body.until and body.until < date.today():
            raise HTTPException(status_code=422, detail="The last day away has already passed.")
        store.state.reception = ReceptionStatus(
            available=False, reason=body.reason, starts=body.starts, until=body.until, note=_clean(body.note),
            set_by=user.username, set_at=_utc())
        store.save()
        span = f"{body.starts or 'now'} to {body.until or 'until further notice'}"
        store.log(user.username, "marked the receptionist as away",
                  f"{'on leave' if body.reason == 'leave' else 'not available'}, {span}")
        return {"status": "away"}

    @router.post("/coordinators")
    def add_coordinator(body: CoordinatorIn, user: User = Depends(admin_only)) -> dict:
        if body.email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", body.email.strip()):
            raise HTTPException(status_code=422, detail="That email address doesn't look right.")
        if body.faculty_id and body.faculty_id not in kb.directory.display:
            raise HTTPException(status_code=404, detail="No such faculty member.")
        name = " ".join(body.name.split())
        entry = CoordinatorEntry(id=uuid.uuid4().hex[:8], name=name, programme=_clean(body.programme),
                                 email=(body.email or "").strip() or None, faculty_id=body.faculty_id or None,
                                 room=(body.room or "").strip().casefold() or None)
        store.state.coordinators.append(entry)
        store.save()
        store.log(user.username, "added a programme coordinator", f"{entry.name} ({entry.programme or 'any programme'})")
        return {"id": entry.id}

    @router.delete("/coordinators/{cid}")
    def remove_coordinator(cid: str, user: User = Depends(admin_only)) -> dict:
        found = next((c for c in store.state.coordinators if c.id == cid), None)
        if found is None:
            raise HTTPException(status_code=404, detail="No such coordinator.")
        store.state.coordinators = [c for c in store.state.coordinators if c.id != cid]
        store.save()
        store.log(user.username, "removed a programme coordinator", found.name)
        return {"status": "removed"}

    @router.post("/coordinators/{cid}/main")
    def make_main_coordinator(cid: str, user: User = Depends(admin_only)) -> dict:
        found = next((c for c in store.state.coordinators if c.id == cid), None)
        if found is None:
            raise HTTPException(status_code=404, detail="No such coordinator.")
        store.state.coordinators = [found, *(c for c in store.state.coordinators if c.id != cid)]
        store.save()
        store.log(user.username, "made a programme coordinator the one visitors are sent to", found.name)
        return {"status": "main"}

    @router.post("/coordinators/{cid}/test")
    def test_coordinator(cid: str, user: User = Depends(admin_only)) -> dict:
        found = next((c for c in store.state.coordinators if c.id == cid), None)
        if found is None or not found.email:
            raise HTTPException(status_code=409, detail="Save an email address for this coordinator first.")
        if mailer is None:
            raise HTTPException(status_code=503, detail="Email isn't available on this kiosk.")
        mid = mailer.send_later(found.name, found.email, "Test from the 8th floor kiosk",
                                f"Hello {found.name},\n\nThis is a test from the 8th Floor AI Receptionist, sent by "
                                f"{user.name or user.username} from the admin page. While the receptionist is away, you "
                                "will get an email like this one when a visitor is sent to you.\n\n"
                                "Sent automatically by the 8th Floor AI Receptionist. Replies to this email are not read.",
                                "test")
        return {"status": "queued", "id": mid}

    # ---------- students marked absent: by a teacher of their class, or the office ----------
    def my_classes(user: User) -> list:
        """The classes this account may mark: every class for the office, the classes they teach for faculty."""
        classes = list(kb.students.classes.values()) if kb.students else []
        if user.role == "admin":
            return classes
        return [c for c in classes if user.faculty_id and user.faculty_id in c.teachers]

    @router.get("/students")
    def students(day: date | None = None, user: User = Depends(current_user)) -> dict:
        """The class lists this account may mark, each student with their absence that day (if any)."""
        day = day or date.today()
        out = []
        for c in my_classes(user):
            rows = []
            for st in sorted((x for x in kb.students.students if x.class_id == c.id), key=lambda x: x.name.casefold()):
                a = store.absent_on(st.reg, day)
                rows.append({"reg": st.reg, "name": st.name,
                             "absent": a.model_dump(mode="json") if a else None})
            out.append({"id": c.id, "name": c.name, "classroom": c.classroom, "students": rows})
        return {"day": day.isoformat(), "classes": out}

    @router.post("/absences")
    def mark_absent(body: AbsenceIn, user: User = Depends(current_user)) -> dict:
        end = body.end or body.start
        if end < body.start:
            raise HTTPException(status_code=422, detail="It ends before it starts.")
        if (end - body.start).days > 60:
            raise HTTPException(status_code=422, detail="Mark at most 60 days at a time.")
        allowed = {c.id for c in my_classes(user)}
        marked = []
        for reg in dict.fromkeys(r.strip() for r in body.regs):
            st = kb.students.student(reg) if kb.students else None
            if st is None:
                raise HTTPException(status_code=404, detail=f"No student with register number {reg}.")
            if st.class_id not in allowed:
                raise HTTPException(status_code=403, detail=f"You can mark only the students of classes you teach "
                                                            f"({st.name} isn't one).")
            # replace what overlaps, so a student has at most one absence on any day
            store.state.absences = [a for a in store.state.absences
                                    if not (a.reg == reg and a.start <= end and body.start <= a.end)]
            a = Absence(id=uuid.uuid4().hex[:10], reg=reg, start=body.start, end=end, note=_clean(body.note),
                        by_user=user.username, by_name=booker_name(user), set_at=_utc())
            store.state.absences.append(a)
            marked.append(st.name)
        store.save()
        span = f"{body.start}" if end == body.start else f"{body.start} to {end}"
        store.log(user.username, "marked students absent", f"{', '.join(marked)} on {span}")
        return {"status": "marked", "students": marked}

    @router.delete("/absences/{reg}")
    def mark_present(reg: str, day: date, user: User = Depends(current_user)) -> dict:
        """Present again on that day; an absence over several days keeps the other days."""
        st = kb.students.student(reg) if kb.students else None
        if st is None:
            raise HTTPException(status_code=404, detail=f"No student with register number {reg}.")
        if st.class_id not in {c.id for c in my_classes(user)}:
            raise HTTPException(status_code=403, detail="You can change only the students of classes you teach.")
        a = store.absent_on(reg, day)
        if a is None:
            return {"status": "present"}
        store.state.absences.remove(a)
        one = timedelta(days=1)
        for lo, hi in ((a.start, day - one), (day + one, a.end)):
            if lo <= hi:
                store.state.absences.append(a.model_copy(update={"id": uuid.uuid4().hex[:10], "start": lo, "end": hi}))
        store.save()
        store.log(user.username, "marked a student present", f"{st.name} on {day}")
        return {"status": "present"}

    # ---------- places: info, closed, photos ----------
    def place_or_404(pid: str):
        if (place := fmap.place(pid)) is None:
            raise HTTPException(status_code=404, detail="That place isn't on the map.")
        return place

    @router.get("/places")
    def places(_: User = Depends(admin_only)) -> list[dict]:
        today = date.today()
        out = []
        for p in fmap.places:
            if p.kind == "hall":
                continue
            card = kb.book.card(p.id)
            closed = store.closure_now(p.id, today)
            out.append({"id": p.id, "label": p.label, "name": card.name, "group": card.group,
                        "info": {k: getattr(card, k) for k in ("name", "about", "hours", "notes", "class_teacher")},
                        "edited": p.id in store.state.place_info, "photo": card.photo,
                        "closed": closed.model_dump(mode="json") if closed else None})
        return out

    @router.put("/places/{pid}/info")
    def edit_info(pid: str, body: InfoEdit, user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        edit = InfoEdit(**{k: _clean(v) for k, v in body.model_dump().items()})
        store.state.place_info[place.id] = edit
        store.save()
        store.log(user.username, "edited place info", place.id)
        return {"status": "saved"}

    @router.delete("/places/{pid}/info")
    def reset_info(pid: str, user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        if store.state.place_info.pop(place.id, None) is not None:
            store.save()
            store.log(user.username, "reset place info", place.id)
        return {"status": "reset"}

    @router.put("/places/{pid}/closed")
    def close_place(pid: str, body: ClosureIn, user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        store.state.closed[place.id] = Closure(reason=" ".join(body.reason.split()), until=body.until,
                                               set_by=user.username, set_at=_utc())
        store.save()
        store.log(user.username, "closed a place", f"{place.id}: {body.reason}")
        return {"status": "closed"}

    @router.delete("/places/{pid}/closed")
    def reopen_place(pid: str, user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        if store.state.closed.pop(place.id, None) is not None:
            store.save()
            store.log(user.username, "reopened a place", place.id)
        return {"status": "open"}

    @router.post("/places/{pid}/photo")
    async def upload_photo(pid: str, photo: UploadFile = File(...), user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        ext = _PHOTO_TYPES.get(photo.content_type or "")
        if ext is None:
            raise HTTPException(status_code=415, detail="Send a JPG, PNG or WebP photo.")
        data = await photo.read()
        if len(data) > MAX_PHOTO:
            raise HTTPException(status_code=413, detail="That photo is too large (6 MB at most).")
        if not _looks_like_image(data):
            raise HTTPException(status_code=415, detail="That file isn't a photo.")
        name = f"admin-{re.sub(r'[^a-z0-9]+', '-', place.id.casefold())}-{datetime.now():%Y%m%d%H%M%S}{ext}"
        photos.mkdir(parents=True, exist_ok=True)
        (photos / name).write_bytes(data)
        store.state.photos[place.id] = name
        store.save()
        store.log(user.username, "uploaded a photo", f"{place.id}: {name}")
        return {"photo": name}

    @router.delete("/places/{pid}/photo")
    def remove_photo(pid: str, user: User = Depends(admin_only)) -> dict:
        place = place_or_404(pid)
        if store.state.photos.pop(place.id, None) is not None:
            store.save()
            store.log(user.username, "removed an uploaded photo", place.id)
        return {"status": "removed"}

    # ---------- the timetable ----------
    @router.get("/timetable")
    def timetable(_: User = Depends(admin_only)) -> dict:
        target = settings.admin.timetable_file
        current = timetables.current()
        return {"file": target.name, "exists": target.exists(),
                "modified": datetime.fromtimestamp(target.stat().st_mtime, timezone.utc).isoformat(timespec="seconds")
                if target.exists() else None,
                "faculty": len(current.faculty) if current else 0,
                "current": store.state.timetable_current,
                "versions": [v.model_dump() for v in reversed(store.state.timetable_versions)]}

    @router.post("/timetable/upload")
    async def upload_timetable(file: UploadFile = File(...), _: User = Depends(admin_only)) -> dict:
        if not (file.filename or "").lower().endswith(".xlsx"):
            raise HTTPException(status_code=415, detail="Upload the timetable as an Excel .xlsx workbook.")
        data = await file.read()
        if len(data) > MAX_XLSX:
            raise HTTPException(status_code=413, detail="That file is too large (15 MB at most).")
        pending, book, changes = timetables.stage(data, Path(file.filename).name)
        return {"pending": pending, "problems": book.problems, "warnings": book.warnings, "changes": changes}

    @router.post("/timetable/publish")
    def publish(body: PublishIn, user: User = Depends(admin_only)) -> dict:
        try:
            version = timetables.publish(body.pending, user.username, body.note)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="That upload isn't waiting any more: upload it again.") from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            store.log(user.username, "tried to publish a timetable", f"failed: {exc}")
            raise HTTPException(status_code=502, detail=f"{exc} The previous timetable is still in use.") from exc
        store.log(user.username, "published a timetable", f"{version.original_name} ({version.faculty} faculty)")
        return {"status": "published", "version": version.model_dump()}

    @router.post("/timetable/discard")
    def discard(body: PublishIn, _: User = Depends(admin_only)) -> dict:
        timetables.discard(body.pending)
        return {"status": "discarded"}

    @router.post("/timetable/restore")
    def restore(body: VersionIn, user: User = Depends(admin_only)) -> dict:
        try:
            version = timetables.restore(body.version)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="No such version.") from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=f"{exc} The timetable didn't change.") from exc
        store.log(user.username, "went back to an earlier timetable", f"{version.original_name} ({version.id})")
        return {"status": "restored", "version": version.model_dump()}

    @router.get("/timetable/download/{version_id}")
    def download(version_id: str, _: User = Depends(admin_only)) -> FileResponse:
        try:
            path = timetables.file(version_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="No such version.") from exc
        v = next(v for v in store.state.timetable_versions if v.id == version_id)
        return FileResponse(path, filename=v.original_name,
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ---------- the change log ----------
    @router.get("/audit")
    def audit(_: User = Depends(admin_only)) -> list[dict]:
        return store.audit()

    return router


def _utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _looks_like_image(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or (data[:4] == b"RIFF" and data[8:12] == b"WEBP")


def main(argv: list[str] | None = None) -> int:
    import argparse
    import getpass

    from kiosk_ui.config import get_settings

    parser = argparse.ArgumentParser(description="Admin accounts for the kiosk's admin dashboard.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the accounts")
    add = sub.add_parser("add-admin", help="add an admin account")
    add.add_argument("username")
    add.add_argument("--name", default="")
    reset = sub.add_parser("reset-password", help="set a new password for an account")
    reset.add_argument("username")
    args = parser.parse_args(argv)
    store = AdminStore(get_settings().admin.data_dir)
    if args.cmd == "list":
        for u in store.users.values():
            print(f"{u.username:20} {u.role:8} {u.name}")
        return 0
    password = getpass.getpass("New password (8+ characters): ")
    if args.cmd == "add-admin":
        store.add_user(args.username, args.name, password, "admin")
        store.log("(command line)", "added an account", f"{args.username} (admin)")
    else:
        if args.username not in store.users:
            print(f"No account called {args.username}.")
            return 1
        store.set_password(args.username, password)
        store.log("(command line)", "set a new password", args.username)
    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
