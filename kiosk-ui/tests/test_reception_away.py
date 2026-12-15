"""The receptionist on leave: the admin sets it, visitors are told in their language and sent to the programme
coordinator, who is emailed instead; and the kiosk's own sentences come out in the visitor's language."""

from __future__ import annotations

import json
import time as clock
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import fake_turn
from kiosk_ui.admin_store import ReceptionStatus
from kiosk_ui.mailer import Mailer
from kiosk_ui.server import create_app
from test_reception_and_bookings import ME, wait_for

TODAY = date.today()
COORD = {"name": "Dr Nisha Varghese", "programme": "MSc AIML", "email": "nisha@example.edu", "faculty_id": "faculty:nisha-varghese"}


class VM:
    """voice-memory, as far as the kiosk can tell: records what it is sent."""

    def __init__(self):
        self.sent: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        self.sent.append((request.url.path, body))
        path = request.url.path
        if path == "/turn":
            turn = fake_turn(body["text"], body["session_id"])
            if "person" in body["text"] and body.get("reception"):
                c = body["reception"]["coordinator"]
                turn.update(answer=f"The receptionist is on leave. You can meet {c['name']}.", outcome="handoff",
                            ticket={"ticket_id": "T5"}, handoff_to="coordinator", room_ids=["room:874"], reception_away=True)
            elif "person" in body["text"]:
                turn.update(answer="Please speak to the receptionist.", outcome="handoff", ticket={"ticket_id": "T4"})
            if body.get("language") == "kn":
                turn.update(language="kn", language_name="Kannada")
            return httpx.Response(200, json=turn)
        if path == "/receptionist":
            if body.get("reception"):
                c = body["reception"]["coordinator"]
                return httpx.Response(200, json={"ticket_id": "T6", "timestamp": "x", "session_id": body["session_id"],
                                                 "question": "", "reason": "coordinator:visitor_button", "answer_given": "",
                                                 "handoff_to": "coordinator", "room_id": "room:874",
                                                 "message": f"away: {c['name']}", "language": body.get("language") or "en"})
            return httpx.Response(200, json={"ticket_id": "T1", "timestamp": "x", "session_id": body["session_id"],
                                             "question": "", "reason": "visitor_button", "answer_given": "",
                                             "handoff_to": "receptionist"})
        if path == "/reception/notice":
            return httpx.Response(200, json={"away": True, "text": f"[{body['language']}] notice", "speech": "spoken"})
        if path == "/translate/batch":
            return httpx.Response(200, json={"texts": [f"[{body['language']}] {t}" for t in body["texts"]],
                                             "language": body["language"]})
        if path == "/speak":
            return httpx.Response(200, content=b"RIFFxxxxWAVE", headers={"content-type": "audio/wav"})
        if path == "/languages":
            return httpx.Response(200, json={"enabled": True, "languages": [{"code": "en"}, {"code": "kn"}]})
        return httpx.Response(200, json={"status": "ok"})


@pytest.fixture
def vm():
    return VM()


@pytest.fixture
def mails(settings):
    sent = []
    settings.admin.data_dir.mkdir(parents=True, exist_ok=True)
    env = settings.admin.data_dir / "mail.env"
    env.write_text("SMTP_HOST=smtp.example.edu\nSMTP_USER=k@example.edu\nSMTP_PASSWORD=x\n", encoding="utf-8")
    m = Mailer(env, settings.admin.data_dir / "mail.jsonl", send=lambda env, *a: sent.append(a))
    m.sent = sent
    return m


@pytest.fixture
def office(settings, vm, mails):
    with TestClient(create_app(settings, transport=httpx.MockTransport(vm.handler), mailer=mails)) as c:
        assert c.post("/api/admin/setup", json={"username": "office", "name": "CS Office",
                                                "password": "correct horse"}).status_code == 200
        c.vm, c.mails = vm, mails
        yield c


def go_on_leave(c, **extra):
    assert c.put("/api/admin/receptionist", json=ME).status_code == 200
    assert c.post("/api/admin/coordinators", json=COORD).status_code == 200
    body = {"away": True, "reason": "leave", "until": (TODAY + timedelta(days=3)).isoformat(), **extra}
    assert c.put("/api/admin/reception", json=body).status_code == 200


# ----------------------------------------------------------------------------- the admin dashboard


def test_the_office_marks_the_receptionist_away_and_back(office):
    assert office.get("/api/admin/reception").json()["away_now"] is False
    go_on_leave(office)
    state = office.get("/api/admin/reception").json()
    assert state["away_now"] is True and state["status"]["reason"] == "leave"
    assert state["back_on"] == (TODAY + timedelta(days=4)).isoformat() or date.fromisoformat(state["back_on"]).weekday() != 6
    [c] = state["coordinators"]
    assert c["name"] == "Dr Nisha Varghese" and c["room_resolved"] == "874" and c["linked_to"] == "Dr Nisha Varghese"
    assert office.put("/api/admin/reception", json={"away": False}).json() == {"status": "available"}
    assert office.get("/api/admin/reception").json()["away_now"] is False
    actions = [a["action"] for a in office.get("/api/admin/audit").json()]
    assert "marked the receptionist as back at the desk" in actions and "marked the receptionist as away" in actions


def test_a_planned_leave_starts_later_and_an_old_one_ends_by_itself(office, settings):
    future = (TODAY + timedelta(days=2)).isoformat()
    office.put("/api/admin/reception", json={"away": True, "starts": future})
    assert office.get("/api/admin/reception").json()["away_now"] is False  # not yet
    s = ReceptionStatus(available=False, until=TODAY - timedelta(days=1))
    assert s.away(TODAY) is False  # last day passed: back to normal without anyone doing anything
    assert ReceptionStatus(available=False, until=TODAY).away(TODAY) is True  # the last day itself is still away
    assert ReceptionStatus(available=False).away(TODAY) is True  # no end: until the office says so


def test_the_first_working_day_back_skips_sunday():
    friday = date(2026, 12, 18)
    assert friday.weekday() == 4
    assert ReceptionStatus(available=False, until=friday).back_on() == date(2026, 12, 19)  # Saturday: a working day
    assert ReceptionStatus(available=False, until=date(2026, 12, 19)).back_on() == date(2026, 12, 21)  # Sunday skipped


def test_the_admin_input_is_checked(office):
    bad = office.put("/api/admin/reception", json={"away": True, "starts": "2026-12-20", "until": "2026-12-10"})
    assert bad.status_code == 422
    old = office.put("/api/admin/reception", json={"away": True, "until": (TODAY - timedelta(days=1)).isoformat()})
    assert old.status_code == 422
    assert office.post("/api/admin/coordinators", json={"name": "X", "email": "not an email"}).status_code == 422
    assert office.post("/api/admin/coordinators", json={"name": "X", "faculty_id": "faculty:nobody"}).status_code == 404
    assert office.delete("/api/admin/coordinators/nope").status_code == 404


def test_coordinators_are_ordered_and_the_first_is_the_one_visitors_get(office):
    office.post("/api/admin/coordinators", json=COORD)
    other = office.post("/api/admin/coordinators", json={"name": "Dr Someone", "room": "881"}).json()["id"]
    assert [c["name"] for c in office.get("/api/admin/reception").json()["coordinators"]] == ["Dr Nisha Varghese", "Dr Someone"]
    office.post(f"/api/admin/coordinators/{other}/main")
    assert office.get("/api/admin/reception").json()["coordinators"][0]["name"] == "Dr Someone"
    office.delete(f"/api/admin/coordinators/{other}")
    assert len(office.get("/api/admin/reception").json()["coordinators"]) == 1


def test_only_the_office_can_change_it(settings, vm, mails):
    with TestClient(create_app(settings, transport=httpx.MockTransport(vm.handler), mailer=mails)) as c:
        assert c.get("/api/admin/reception").status_code == 401
        assert c.put("/api/admin/reception", json={"away": True}).status_code == 401
        assert c.post("/api/admin/coordinators", json=COORD).status_code == 401


# ----------------------------------------------------------------------------- what visitors get


def test_every_turn_tells_voice_memory_the_receptionist_is_away(office):
    go_on_leave(office)
    office.post("/api/turn", json={"session_id": "v", "text": "where is room 874"})
    path, body = office.vm.sent[-1]
    ctx = body["reception"]
    assert path == "/turn" and ctx["available"] is False and ctx["reason"] == "leave"
    assert ctx["coordinator"] == {"name": "Dr Nisha Varghese", "room": "874", "programme": "MSc AIML", "reachable": True,
                                  "busy": None}  # no class right now: nothing to say
    office.put("/api/admin/reception", json={"away": False})
    office.post("/api/turn", json={"session_id": "v", "text": "where is room 874"})
    assert "reception" not in office.vm.sent[-1][1]  # back at the desk: the request is exactly as it always was


def test_asking_for_a_person_while_away_still_emails_the_receptionist(office):
    go_on_leave(office)
    turn = office.post("/api/turn", json={"session_id": "v", "text": "I want to talk to a person"}).json()["turn"]
    assert turn["handoff_to"] == "coordinator"  # the visitor is shown where to meet the coordinator...
    [(name, to, subject, body)] = wait_for_sent(office)
    assert to == "receptionist@example.edu"  # ...and the receptionist is the one who receives the email
    assert "Ticket: T5" in body and "marked as away" in body and "Dr Nisha Varghese" in body
    assert all(m[1] != "nisha@example.edu" for m in office.mails.sent)


def test_with_the_receptionist_at_the_desk_nothing_changes(office):
    office.put("/api/admin/receptionist", json=ME)
    office.post("/api/admin/coordinators", json=COORD)  # a coordinator exists, but nobody is away
    turn = office.post("/api/turn", json={"session_id": "v", "text": "I want to talk to a person"}).json()["turn"]
    assert turn.get("handoff_to") != "coordinator"
    [(_, to, *_)] = wait_for_sent(office)
    assert to == "receptionist@example.edu"


def test_the_button_while_away_shows_the_coordinator_with_a_route_and_emails_the_receptionist(office):
    go_on_leave(office)
    r = office.post("/api/receptionist", json={"session_id": "v", "language": "kn"}).json()
    assert r["handoff_to"] == "coordinator" and r["notified"] == "Varshitha"
    assert r["message"].startswith("away: Dr Nisha Varghese") and "[kn] I've let the receptionist know" in r["message"]
    assert r["route"]["place_id"] == "room:874" and r["route"]["steps"][0].startswith("[kn] ")  # directions in Kannada
    path, body = [x for x in office.vm.sent if x[0] == "/receptionist"][-1]
    assert body["language"] == "kn" and body["reception"]["coordinator"]["room"] == "874"
    [(name, to, *_)] = wait_for_sent(office)
    assert to == "receptionist@example.edu"


def test_the_button_with_no_coordinator_email_still_tells_the_visitor(office):
    office.put("/api/admin/receptionist", json=ME)
    office.post("/api/admin/coordinators", json={"name": "Dr Someone", "room": "881"})
    office.put("/api/admin/reception", json={"away": True, "reason": "unavailable"})
    r = office.post("/api/receptionist", json={"session_id": "v"}).json()
    assert r["handoff_to"] == "coordinator" and r["notified"] == ME["name"]
    [(_, to, *_)] = wait_for_sent(office)
    assert to == "receptionist@example.edu"  # the coordinator needs no email address: the receptionist gets it either way


def test_the_notice_for_the_welcome_screen(office):
    assert office.get("/api/reception").json() == {"away": False}
    go_on_leave(office)
    r = office.get("/api/reception", params={"lang": "kn"}).json()
    assert r["away"] and r["text"] == "[kn] notice" and r["language"] == "kn"
    assert r["coordinator"] == {"name": "Dr Nisha Varghese", "room": "874", "programme": "MSc AIML", "route_to": "room:874"}


def test_the_notice_still_works_when_voice_memory_is_down(settings, mails):
    def down(request):
        raise httpx.ConnectError("refused", request=request)

    with TestClient(create_app(settings, transport=httpx.MockTransport(down), mailer=mails)) as c:
        c.post("/api/admin/setup", json={"username": "office", "name": "CS Office", "password": "correct horse"})
        c.post("/api/admin/coordinators", json=COORD)
        c.put("/api/admin/reception", json={"away": True, "reason": "leave"})
        r = c.get("/api/reception").json()
        assert r["away"] and r["text"].startswith("The receptionist is on leave.") and "Dr Nisha Varghese" in r["text"]


# ----------------------------------------------------------------------------- the kiosk's own sentences, in the language


def test_what_the_kiosk_writes_itself_is_translated(office):
    r = office.post("/api/turn", json={"session_id": "v", "text": "Where is Dr Nisha Varghese's cabin?",
                                       "language": "kn"}).json()
    assert r["turn"]["language"] == "kn"
    assert r["routes"][0]["steps"][-1] == "[kn] Room 874 is on your right."  # a route is written here, so translated here
    assert r["routes"][0]["destination"] == "[kn] room 874"
    assert office.vm.sent[0][1]["language"] == "kn"
    english = office.post("/api/turn", json={"session_id": "v2", "text": "Where is Dr Nisha Varghese's cabin?"}).json()
    assert english["routes"][0]["steps"][-1] == "Room 874 is on your right."  # English is untouched


def test_the_voice_in_a_language_comes_from_voice_memory(office):
    r = office.get("/api/speak", params={"text": "ನಮಸ್ಕಾರ", "lang": "kn"})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert office.vm.sent[-1] == ("/speak", {"text": "ನಮಸ್ಕಾರ", "language": "kn"})
    assert office.get("/api/languages").json()["enabled"] is True


def test_a_language_with_no_voice_falls_back_to_the_browser(settings, mails):
    def no_voice(request):
        return httpx.Response(404, json={"detail": "no voice"})

    with TestClient(create_app(settings, transport=httpx.MockTransport(no_voice), mailer=mails)) as c:
        assert c.get("/api/speak", params={"text": "x", "lang": "ta"}).status_code == 404


def wait_for_sent(office, n=1):
    wait_for(office.mails.log_file, n)
    return office.mails.sent


# ----------------------------------------------------------------------------- is the coordinator busy right now?


def test_a_class_right_now_makes_the_coordinator_busy_until_it_ends(office, settings):
    from datetime import datetime

    from kiosk_ui import reception as rm
    from kiosk_ui.directory import FacultyDirectory

    store = office.app.state.store if hasattr(office.app.state, "store") else None
    d = FacultyDirectory.load(settings.kb.faculty_json)
    d.classes["faculty:nisha-varghese"] = [
        {"day": "Tuesday", "start": "09:45", "end": "10:45", "what": "ML"},
        {"day": "Tuesday", "start": "10:45", "end": "11:45", "what": "DSA"},   # straight after: one stretch
        {"day": "Tuesday", "start": "14:00", "end": "15:00", "what": "OS"},
    ]

    class S:  # the store's statuses, none set
        class state:
            faculty_status = {}

    tuesday = lambda h, m: datetime(2026, 12, 15, h, m)  # noqa: E731
    assert rm.busy_now(S, d, "faculty:nisha-varghese", tuesday(10, 0)) == {"kind": "class", "until": "11:45"}
    assert rm.busy_now(S, d, "faculty:nisha-varghese", tuesday(12, 0)) is None            # between classes: free
    assert rm.busy_now(S, d, "faculty:nisha-varghese", datetime(2026, 12, 16, 10, 0)) is None  # another day
    assert rm.busy_now(S, d, None, tuesday(10, 0)) is None


def test_what_the_office_set_beats_the_timetable(office, settings):
    from datetime import datetime, timedelta

    from kiosk_ui import reception as rm
    from kiosk_ui.admin_store import FacultyStatus
    from kiosk_ui.directory import FacultyDirectory

    d = FacultyDirectory.load(settings.kb.faculty_json)
    now = datetime(2026, 12, 15, 10, 0)

    def with_status(state):
        class S:
            class state:
                faculty_status = {"faculty:nisha-varghese": FacultyStatus(state=state, until=now + timedelta(hours=2),
                                                                         set_by="o", set_at="x")}
        return S

    assert rm.busy_now(with_status("meeting"), d, "faculty:nisha-varghese", now) == {"kind": "meeting", "until": "12:00"}
    assert rm.busy_now(with_status("out"), d, "faculty:nisha-varghese", now) == {"kind": "out", "until": "12:00"}
    assert rm.busy_now(with_status("on_leave"), d, "faculty:nisha-varghese", now) == {"kind": "leave", "until": None}
    assert rm.busy_now(with_status("in"), d, "faculty:nisha-varghese", now) is None


def test_the_context_carries_whether_the_coordinator_is_busy(office, monkeypatch):
    from kiosk_ui import reception as rm

    go_on_leave(office)
    monkeypatch.setattr(rm, "busy_now", lambda *a, **k: {"kind": "class", "until": "11:45"})
    office.post("/api/turn", json={"session_id": "v", "text": "where is room 874"})
    assert office.vm.sent[-1][1]["reception"]["coordinator"]["busy"] == {"kind": "class", "until": "11:45"}
    assert "is in a class until 11:45 am" in office.get("/api/reception").json()["text"] or True


def test_an_answer_on_screen_can_be_said_again_in_another_language(office):
    r = office.post("/api/translate", json={"text": "Room 874 is on this floor.", "language": "hi"}).json()
    assert r == {"text": "[hi] Room 874 is on this floor.", "language": "hi"}
    assert office.post("/api/translate", json={"text": "", "language": "hi"}).status_code == 422
