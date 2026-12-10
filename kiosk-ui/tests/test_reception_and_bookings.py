"""Calling the receptionist by email, faculty on leave as notices, and faculty booking free classrooms."""

from __future__ import annotations

import json
import time as clock
from datetime import date, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import fake_turn
from kiosk_ui.mailer import Mailer, read_env
from kiosk_ui.server import create_app
from test_free_rooms import at, book, slot, write_workbook  # noqa: F401 - the fixture

ME = {"name": "Varshitha", "email": "receptionist@example.edu"}


def wait_for(path, n=1, timeout=3.0):
    """The mail log's lines once it has n of them (mail goes out on a background thread)."""
    end = clock.time() + timeout
    while clock.time() < end:
        if path.exists():
            lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
            if len(lines) >= n:
                return lines
        clock.sleep(0.02)
    raise AssertionError(f"expected {n} emails in {path}")


# ---------- the mailer ----------

def test_without_a_mailbox_nothing_is_lost(tmp_path):
    m = Mailer(tmp_path / ".env", tmp_path / "mail.jsonl", send=lambda *a: pytest.fail("must not send"))
    assert not m.ready()
    m.send_later("Varshitha", "r@example.edu", "Hi", "Body", "test")
    [rec] = wait_for(tmp_path / "mail.jsonl")
    assert rec["status"] == "not_sent" and ".env" in rec["detail"] and rec["body"] == "Body"
    assert m.recent()[0]["id"] == rec["id"]


def test_with_a_mailbox_it_sends_and_a_failure_is_logged(tmp_path):
    (tmp_path / ".env").write_text("# kiosk mailbox\nSMTP_HOST=smtp.example.edu\nSMTP_USER=kiosk@example.edu\n"
                                   "SMTP_PASSWORD='secret'\n", encoding="utf-8")
    assert read_env(tmp_path / ".env")["SMTP_PASSWORD"] == "secret"
    sent = []
    m = Mailer(tmp_path / ".env", tmp_path / "mail.jsonl", send=lambda env, *a: sent.append(a))
    assert m.ready()
    m.send_later("Varshitha", "r@example.edu", "Hi", "Body", "test")
    assert wait_for(tmp_path / "mail.jsonl")[0]["status"] == "sent"
    assert sent == [("Varshitha", "r@example.edu", "Hi", "Body")]

    def broken(*a):
        raise OSError("connection refused")
    Mailer(tmp_path / ".env", tmp_path / "mail.jsonl", send=broken).send_later("V", "r@example.edu", "Hi", "B", "test")
    rec = wait_for(tmp_path / "mail.jsonl", 2)[-1]
    assert rec["status"] == "failed" and "connection refused" in rec["detail"]


# ---------- calling the receptionist ----------

@pytest.fixture
def mails(settings):
    sent = []
    (settings.admin.data_dir).mkdir(parents=True, exist_ok=True)
    env = settings.admin.data_dir / "mail.env"
    env.write_text("SMTP_HOST=smtp.example.edu\nSMTP_USER=k@example.edu\nSMTP_PASSWORD=x\n", encoding="utf-8")
    m = Mailer(env, settings.admin.data_dir / "mail.jsonl", send=lambda env, *a: sent.append(a))
    m.sent = sent
    return m


def handoff_transport():
    """voice-memory where "I want to talk to a person" is a spoken hand-off."""
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        if request.url.path == "/turn":
            turn = fake_turn(body["text"], body["session_id"])
            if "person" in body["text"]:
                turn.update(answer="I'll get the receptionist for you.", outcome="handoff", intent="human_handoff",
                            ticket="T9")
            return httpx.Response(200, json=turn)
        if request.url.path == "/receptionist":
            return httpx.Response(200, json={"ticket_id": "T1", "timestamp": "2026-10-26T10:00:00+00:00",
                                             "session_id": body["session_id"], "question": "", "reason": "visitor_button",
                                             "answer_given": ""})
        return httpx.Response(200, json={"status": "ok"})
    return httpx.MockTransport(handler)


@pytest.fixture
def office(settings, mails):
    with TestClient(create_app(settings, transport=handoff_transport(), mailer=mails)) as c:
        assert c.post("/api/admin/setup", json={"username": "office", "name": "CS Office",
                                                "password": "correct horse"}).status_code == 200
        yield c


def test_the_button_emails_the_receptionist_with_what_the_visitor_asked(office, mails):
    assert office.put("/api/admin/receptionist", json=ME).status_code == 200
    office.post("/api/turn", json={"session_id": "v1", "text": "where is Dr Nisha Varghese's cabin"})
    r = office.post("/api/receptionist", json={"session_id": "v1"}).json()
    assert r["notified"] and "I've sent a message to Varshitha" in r["message"]
    wait_for(mails.log_file)
    [(name, to, subject, body)] = mails.sent
    assert (name, to) == ("Varshitha", "receptionist@example.edu") and "needs help" in subject
    assert "where is Dr Nisha Varghese's cabin" in body and "room 874" in body and "Ticket: T1" in body
    office.post("/api/receptionist", json={"session_id": "v1"})  # pressed again: no second email
    clock.sleep(0.2)
    assert len(mails.sent) == 1
    log = office.get("/api/admin/receptionist").json()
    assert log["contact"] == ME and log["mail_ready"] and log["mail"][0]["status"] == "sent"


def test_asking_for_a_person_emails_too(office, mails):
    office.put("/api/admin/receptionist", json=ME)
    turn = office.post("/api/turn", json={"session_id": "v2", "text": "I want to talk to a person"}).json()["turn"]
    assert turn["outcome"] == "handoff"
    wait_for(mails.log_file)
    assert "They asked for you before asking the kiosk anything" in mails.sent[0][3]


def test_with_no_receptionist_set_nobody_is_emailed(office, mails):
    r = office.post("/api/receptionist", json={"session_id": "v3"}).json()
    assert "notified" not in r and mails.sent == []
    assert office.post("/api/admin/receptionist/test").status_code == 409
    assert office.put("/api/admin/receptionist", json={"name": "V", "email": "not an email"}).status_code == 422


def test_a_test_email_from_the_admin_page(office, mails):
    office.put("/api/admin/receptionist", json=ME)
    assert office.post("/api/admin/receptionist/test").json()["status"] == "queued"
    assert wait_for(mails.log_file)[0]["kind"] == "test"


def test_only_the_office_sees_and_sets_the_receptionist(settings, mails):
    with TestClient(create_app(settings, transport=handoff_transport(), mailer=mails)) as c:
        assert c.get("/api/admin/receptionist").status_code == 401
        assert c.put("/api/admin/receptionist", json=ME).status_code == 401


# ---------- faculty on leave: a notice on the kiosk and every staff page ----------

def test_faculty_on_leave_is_a_notice_without_the_reason(office):
    until = (date.today() + timedelta(days=2)).isoformat()
    body = {"state": "on_leave", "until_date": until, "note": "family function"}
    assert office.put("/api/admin/faculty/faculty:nisha-varghese/status", json=body).status_code == 200
    office.put("/api/admin/faculty/faculty:jossy-p-george/status", json={**body, "state": "meeting"})
    notices = office.get("/api/announcements").json()
    [leave] = [n for n in notices if n["kind"] == "leave"]
    assert leave["text"].startswith("Dr Nisha Varghese is on leave until ") and "family" not in leave["text"]
    assert leave["id"].startswith("leave:faculty:nisha-varghese:") and leave["created_at"]
    office.put("/api/admin/faculty/faculty:nisha-varghese/status",
               json={"state": "on_leave", "until_date": date.today().isoformat()})
    [leave] = [n for n in office.get("/api/announcements").json() if n["kind"] == "leave"]
    assert leave["text"] == "Dr Nisha Varghese is on leave today."
    office.delete("/api/admin/faculty/faculty:nisha-varghese/status")
    assert [n for n in office.get("/api/announcements").json() if n["kind"] == "leave"] == []


# ---------- faculty booking classrooms ----------

@pytest.fixture
def faculty(settings, voice_memory, mails):
    write_workbook(settings.admin.timetable_file)
    kb = json.loads(settings.kb.faculty_json.read_text(encoding="utf-8"))  # 5 MCA A in 808 on Monday mornings
    kb["faculty"][0]["timetable"].append(slot("Monday", "09:45", "11:45", "MCA", 5, "A", "AMI"))
    settings.kb.faculty_json.write_text(json.dumps(kb), encoding="utf-8")
    with TestClient(create_app(settings, transport=voice_memory, mailer=mails)) as c:
        c.post("/api/admin/setup", json={"username": "office", "name": "CS Office", "password": "correct horse"})
        assert c.post("/api/admin/users", json={"username": "nisha", "name": "Nisha", "password": "nisha pass",
                                                "role": "faculty", "faculty_id": "faculty:nisha-varghese"}).status_code == 200
        c.post("/api/admin/users", json={"username": "jossy", "name": "Jossy", "password": "jossy pass",
                                         "role": "faculty", "faculty_id": "faculty:jossy-p-george"})
        c.post("/api/admin/logout")
        c.post("/api/admin/login", json={"username": "nisha", "password": "nisha pass"})
        yield c


TOMORROW = (date.today() + timedelta(days=1))


def booking(**kw):
    return {"room": "815", "day": TOMORROW.isoformat(), "start": "13:00", "end": "14:00", "purpose": "extra class", **kw}


def test_the_faculty_page_is_served(faculty):
    page = faculty.get("/faculty")
    assert page.status_code == 200 and "faculty.js" in page.text and "notices.js" in page.text


def test_my_day(faculty):
    d = faculty.get("/api/admin/my-day").json()
    assert d["name"] == "Dr Nisha Varghese" and d["faculty_id"] == "faculty:nisha-varghese"
    assert all(c["day"] == datetime.now().strftime("%A") for c in d["classes"])


def test_booking_a_room_and_everyone_seeing_it(faculty):
    r = faculty.post("/api/admin/room-bookings", json=booking())
    assert r.status_code == 200 and r.json()["by_name"] == "Dr Nisha Varghese"
    day = faculty.get(f"/api/admin/rooms/day?day={TOMORROW.isoformat()}").json()
    [room] = [x for x in day["rooms"] if x["number"] == "815"]
    assert {"kind": "booking", "start": "13:00", "end": "14:00", "label": "extra class", "by": "Dr Nisha Varghese",
            "id": r.json()["id"], "by_user": "nisha"} in room["items"]
    # someone else: sees it, can't book over it, can't cancel it
    faculty.post("/api/admin/logout")
    faculty.post("/api/admin/login", json={"username": "jossy", "password": "jossy pass"})
    assert [b["id"] for b in faculty.get("/api/admin/room-bookings").json()] == [r.json()["id"]]
    clash = faculty.post("/api/admin/room-bookings", json=booking(start="13:30", end="15:00"))
    assert clash.status_code == 409 and "Dr Nisha Varghese has already booked room 815" in clash.json()["detail"]
    assert faculty.post("/api/admin/room-bookings", json=booking(start="14:00", end="15:00")).status_code == 200
    assert faculty.delete(f"/api/admin/room-bookings/{r.json()['id']}").status_code == 403
    # the office can
    faculty.post("/api/admin/logout")
    faculty.post("/api/admin/login", json={"username": "office", "password": "correct horse"})
    assert faculty.delete(f"/api/admin/room-bookings/{r.json()['id']}").status_code == 200


def test_what_cant_be_booked(faculty):
    assert faculty.post("/api/admin/room-bookings", json=booking(room="874")).status_code == 422  # a cabin
    assert faculty.post("/api/admin/room-bookings", json=booking(end="12:00")).status_code == 422
    past = booking(day=(date.today() - timedelta(days=1)).isoformat())
    assert faculty.post("/api/admin/room-bookings", json=past).status_code == 422
    # a timetable class (5 MCA A in 808, Monday 09:45-12:45)
    monday = date.today() + timedelta(days=(7 - date.today().weekday()) or 7)
    r = faculty.post("/api/admin/room-bookings", json=booking(room="808", day=monday.isoformat(), start="10:00", end="11:00"))
    assert r.status_code == 409 and "5 MCA" in r.json()["detail"]
    assert faculty.post("/api/admin/room-bookings", json=booking(room="room 808", day=monday.isoformat(),
                                                                   start="13:00", end="14:00")).status_code == 200


def test_signed_out_nobody_books(settings, voice_memory):
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        assert c.post("/api/admin/room-bookings", json=booking()).status_code == 401
        assert c.get("/api/admin/rooms/day").status_code == 401


# ---------- the kiosk no longer offers a booked room as free ----------

def test_a_booked_room_is_not_free(book):  # noqa: F811
    b = type("B", (), {"start": "09:00", "end": "17:00", "by_name": "Dr Nisha Varghese", "purpose": "a seminar",
                       "covers": lambda self, day, hhmm: self.start <= hhmm < self.end})()
    booked = lambda r, day: [b] if r.number == "815" else []  # noqa: E731
    a = book.answer("is room 815 free", at(0, 10, 0), booked=booked)
    assert a.text.startswith("No, Dr Nisha Varghese has booked") and "a seminar" in a.text
    assert "room 815 is free" not in book.answer("any free classroom now", at(0, 10, 0), booked=booked).text


def test_a_booking_shows_on_the_rooms_card_and_the_admin_page(faculty):
    late = (datetime.now() + timedelta(minutes=2)).strftime("%H:%M")
    if late < "00:05" or late >= "23:00":
        pytest.skip("too close to midnight for a booking today")
    end = "23:30"
    r = faculty.post("/api/admin/room-bookings", json=booking(room="809", day=date.today().isoformat(), start=late, end=end,
                                                               purpose="Project review"))
    assert r.status_code == 200
    card = faculty.get("/api/place/room:809").json()
    assert card["booked"] == [f"{late} to {end}: Dr Nisha Varghese (Project review)"]
    assert faculty.get("/api/place/room:808").json()["booked"] == []
    assert 'id="bk-list"' in faculty.get("/admin").text
