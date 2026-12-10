"""Students marked absent by a teacher of their class (or the office), and what the kiosk then says about them."""

from __future__ import annotations

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from kiosk_ui.server import create_app
from test_students import TEACHERS, at, book  # noqa: F401 - the fixture

TODAY = date.today()


def test_an_absent_student_is_not_sent_to_the_classroom(book):  # noqa: F811
    monday = at("Monday", "10:00")
    absent = lambda reg, day: reg == "9900001" and day == monday.date()  # noqa: E731
    a = book.answer("where is Riya Menon", monday, TEACHERS, absent=absent)
    assert "marked absent today" in a.text and a.room_id is None and "receptionist" in a.text
    assert book.answer("where is Kabir Rao", monday, TEACHERS, absent=absent).room_id == "room:815"  # others as before
    assert book.answer("where is Riya Menon", at("Tuesday", "10:00"), TEACHERS, absent=absent).text.find("absent") < 0


def test_who_teaches_a_class(book):  # noqa: F811
    assert book.classes["5-msaim"].teachers == {f"faculty:t{i}" for i in range(7)}  # not t7: 2 MSAIM


@pytest.fixture
def kiosk(settings, voice_memory):
    kb = json.loads(settings.kb.faculty_json.read_text(encoding="utf-8"))
    kb["faculty"][0]["timetable"].append({"day": "Monday", "start_time": "09:45", "end_time": "11:45",
                                          "raw": "9.45 to 11.45 am - 5 MSAIM SP LAB"})  # Dr Nisha Varghese teaches it
    settings.kb.faculty_json.write_text(json.dumps(kb), encoding="utf-8")
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        c.post("/api/admin/setup", json={"username": "office", "name": "CS Office", "password": "correct horse"})
        for user, cid in (("nisha", "faculty:nisha-varghese"), ("jossy", "faculty:jossy-p-george")):
            c.post("/api/admin/users", json={"username": user, "name": user, "password": f"{user} pass1",
                                             "role": "faculty", "faculty_id": cid})
        c.post("/api/admin/logout")
        yield c


def login(c, user, password=None):
    c.post("/api/admin/logout")
    assert c.post("/api/admin/login", json={"username": user, "password": password or f"{user} pass1"}).status_code == 200


def absent_regs(c, day=TODAY):
    [cls] = c.get(f"/api/admin/students?day={day}").json()["classes"]
    return {s["reg"] for s in cls["students"] if s["absent"]}


def test_the_teacher_marks_a_student_absent_and_the_kiosk_says_so(kiosk):
    login(kiosk, "nisha")
    [cls] = kiosk.get("/api/admin/students").json()["classes"]
    assert cls["name"] == "5th semester MSc AIML" and len(cls["students"]) >= 10
    r = kiosk.post("/api/admin/absences", json={"regs": ["9900001"], "start": TODAY.isoformat(), "note": "fever"})
    assert r.status_code == 200 and r.json()["students"] == ["Riya Menon"]
    assert absent_regs(kiosk) == {"9900001"}
    turn = kiosk.post("/api/turn", json={"session_id": "s1", "text": "Where is Riya Menon?"}).json()["turn"]
    assert turn["answered_by"] == "kiosk_students" and "marked absent today" in turn["answer"]
    assert "fever" not in turn["answer"] and turn["room_ids"] == []
    assert kiosk.delete(f"/api/admin/absences/9900001?day={TODAY}").status_code == 200
    assert absent_regs(kiosk) == set()
    turn = kiosk.post("/api/turn", json={"session_id": "s1", "text": "Where is Riya Menon?"}).json()["turn"]
    assert "absent" not in turn["answer"]


def test_only_their_own_classes_for_a_teacher_every_class_for_the_office(kiosk):
    login(kiosk, "jossy")  # teaches no class on the roster
    assert kiosk.get("/api/admin/students").json()["classes"] == []
    r = kiosk.post("/api/admin/absences", json={"regs": ["9900001"], "start": TODAY.isoformat()})
    assert r.status_code == 403
    assert kiosk.delete(f"/api/admin/absences/9900001?day={TODAY}").status_code == 403
    login(kiosk, "office", "correct horse")
    assert kiosk.post("/api/admin/absences", json={"regs": ["9900002"], "start": TODAY.isoformat()}).status_code == 200
    assert absent_regs(kiosk) == {"9900002"}
    assert kiosk.post("/api/admin/absences", json={"regs": ["0000000"], "start": TODAY.isoformat()}).status_code == 404


def test_several_days_and_present_again_on_one_of_them(kiosk):
    login(kiosk, "nisha")
    end = TODAY + timedelta(days=4)
    kiosk.post("/api/admin/absences", json={"regs": ["9900003"], "start": TODAY.isoformat(), "end": end.isoformat()})
    middle = TODAY + timedelta(days=2)
    kiosk.delete(f"/api/admin/absences/9900003?day={middle}")
    assert [bool(absent_regs(kiosk, TODAY + timedelta(days=i))) for i in range(6)] == [True, True, False, True, True, False]
    # marking again over those days replaces, never doubles
    kiosk.post("/api/admin/absences", json={"regs": ["9900003"], "start": TODAY.isoformat()})
    assert absent_regs(kiosk) == {"9900003"} and not absent_regs(kiosk, TODAY + timedelta(days=1))
    bad = kiosk.post("/api/admin/absences", json={"regs": ["9900003"], "start": end.isoformat(), "end": TODAY.isoformat()})
    assert bad.status_code == 422


def test_signed_out_nobody_sees_the_class_list(settings, voice_memory):
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        assert c.get("/api/admin/students").status_code == 401
        assert c.post("/api/admin/absences", json={"regs": ["9900001"], "start": TODAY.isoformat()}).status_code == 401
