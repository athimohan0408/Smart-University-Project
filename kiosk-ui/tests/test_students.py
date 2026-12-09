from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from kiosk_ui.config import MODULE_ROOT
from kiosk_ui.server import create_app
from kiosk_ui.students import Student, StudentBook

ROSTER = MODULE_ROOT / "data" / "students.example.yaml"  # made-up students; the real list stays off GitHub
REAL = MODULE_ROOT / "data" / "students.yaml"
TEACHERS = ["Nisha Varghese", "Jobin Francis", "Neha Singhal"]


def at(day: str, hhmm: str) -> datetime:
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"]
    h, m = (int(p) for p in hhmm.split(":"))
    return datetime(2026, 11, 30) + timedelta(days=days.index(day), hours=h, minutes=m)  # 30 Nov 2026: a Monday


@pytest.fixture
def book(tmp_path: Path) -> StudentBook:
    """The example roster, with a small timetable in faculty.json's shape."""
    lines = [("Monday", "09:45", "11:45", "9.45 to 11.45 am - 5 MSAIM SP LAB"),
             ("Monday", "11:45", "12:45", "11.45 to 12.45pm - 5 MSAIM MOT"),
             ("Monday", "11:45", "12:45", "11.45 to 12.45pm - 5 MSAIM MOP"),
             ("Thursday", "11:45", "12:45", "11.45 to 12.45pm - 5 MSAIM ADA"),
             ("Thursday", "11:45", "12:45", "11.45 to 12.45pm - 5 MSAIM TML"),
             ("Saturday", "10:00", "12:00", "10 to 12 pm - 5 MSAIM ADA"),
             ("Saturday", "10:00", "12:00", "10 to 12 pm - 5 MSAIM ADA LAB"),
             ("Friday", "09:45", "10:45", "9.45 to 10.45 am - 2 MSAIM ML")]  # another class: ignored
    faculty = {"faculty": [{"id": f"t{i}", "full_name": f"T {i}", "timetable": [
        {"day": d, "start_time": s, "end_time": e, "raw": raw}]} for i, (d, s, e, raw) in enumerate(lines)]}
    path = tmp_path / "faculty.json"
    path.write_text(json.dumps(faculty), encoding="utf-8")
    return StudentBook.load(ROSTER, path)


@pytest.mark.skipif(not REAL.exists(), reason="the real class list is kept off GitHub")
def test_roster_is_the_whole_class_with_one_elective_from_each_bucket():
    raw = yaml.safe_load(REAL.read_text(encoding="utf-8"))["classes"][0]
    students = raw["students"]
    assert len(students) == 56 and len({s["reg"] for s in students}) == 56
    for s in students:
        assert "email" not in s and "phone" not in s  # never handed to a visitor
        if s.get("electives"):  # a class list may not say who takes which elective; when it does, one from each bucket
            assert len(s["electives"]) == 2
            assert (s["electives"][0] in ("ADA", "TML")) and (s["electives"][1] in ("MOT", "MOP"))
    if all(s.get("electives") for s in students):
        count = lambda code: sum(code in s["electives"] for s in students)
        assert (count("ADA"), count("TML"), count("MOT"), count("MOP")) == (28, 28, 24, 32)  # the department's lists


@pytest.mark.skipif(not REAL.exists(), reason="the real class list is kept off GitHub")
def test_every_student_on_the_real_list_is_found_by_full_name_or_register_number(tmp_path):
    book = StudentBook.load(REAL, tmp_path / "no-timetable.json")
    for s in book.students:
        for asked in (f"where is {s.name}?", f"which class is {s.reg} in"):
            found, _ = book.match(asked, TEACHERS)
            assert [x.reg for x in found] == [s.reg], asked


def test_a_student_whose_electives_are_not_known_gets_the_choices_not_a_guess(book):
    book.students.append(Student(reg="9900099", name="Kiran Das", class_id="5-msaim", electives=[], names=["Kiran Das"]))
    # Monday 11:45: MOT or MLOps. Both named with their rooms; no route, because either could be wrong
    a = book.answer("where is Kiran Das", at("Monday", "12:00"), TEACHERS)
    assert "MLOps in room 815" in a.text and "Modern Optimization Techniques in room 811" in a.text
    assert "until 12:45" in a.text and "don't know which one Kiran Das takes" in a.text and a.room_id is None
    # a period everyone has is answered as before, with its route
    a = book.answer("where is Kiran Das", at("Monday", "10:00"), TEACHERS)
    assert "the Speech Processing lab" in a.text and a.room_id == "room:815"
    # Saturday 10:00: only ADA (and its lab) is on: one choice, for those who take it
    a = book.answer("where is Kiran Das", at("Saturday", "10:30"), TEACHERS)
    assert "Advanced Data Analytics in room 811, for the students who take it" in a.text and a.room_id is None
    # nothing now: the next period is Thursday's elective, both choices named
    a = book.answer("where is Kiran Das", at("Monday", "13:00"), TEACHERS)
    assert "next class is an elective on Thursday at 11:45" in a.text and "TinyML in room 815" in a.text
    assert a.room_id is None
    # a student with electives listed is unchanged
    assert book.answer("where is Riya Menon", at("Monday", "12:00"), TEACHERS).room_id == "room:815"


def test_elective_rooms_follow_each_students_own_electives(book):
    # Monday 11:45: bucket 2. Riya takes MLOps (815), Kabir Modern Optimization (MCA Lab, 811)
    a = book.answer("where is Riya Menon", at("Monday", "12:00"), TEACHERS)
    assert "MLOps" in a.text and "until 12:45" in a.text and a.room_id == "room:815"
    a = book.answer("where is Kabir Rao?", at("Monday", "12:00"), TEACHERS)
    assert "Modern Optimization Techniques" in a.text and a.room_id == "room:811"
    # Thursday 11:45: bucket 1. ADA in the MCA Lab, TinyML in 815
    assert book.answer("where is Riya", at("Thursday", "12:00"), TEACHERS).room_id == "room:811"
    assert book.answer("where is Kabir Rao", at("Thursday", "12:00"), TEACHERS).room_id == "room:815"


def test_core_sessions_are_in_the_classroom_and_a_lab_is_named_once(book):
    a = book.answer("where is Tara Joseph", at("Monday", "10:00"), TEACHERS)
    assert "the Speech Processing lab" in a.text and a.room_id == "room:815"
    a = book.answer("which class is Riya Menon in", at("Saturday", "10:30"), TEACHERS)
    assert "the class right now is Advanced Data Analytics, until 12:00" in a.text  # ADA + ADA LAB: one subject


def test_no_class_now_gives_the_next_one_and_never_claims_where_they_are(book):
    a = book.answer("where is Riya Menon", at("Monday", "09:10"), TEACHERS)
    assert "no class for them right now" in a.text and "can't say exactly where they are" in a.text
    assert "Speech Processing lab today at 09:45" in a.text and a.room_id == "room:815"
    a = book.answer("where is Riya Menon", at("Thursday", "15:00"), TEACHERS)
    assert "on Saturday at 10:00" in a.text and a.room_id == "room:811"


def test_register_number_and_spelling_from_the_elective_list(book):
    assert book.answer("which room is 9900001 in", at("Monday", "12:00"), TEACHERS).text.startswith("Riya Menon")
    assert book.answer("where is Meera Santosh Kumar", at("Monday", "12:00"),
                       TEACHERS).text.startswith("Meera Santhosh Kumar")


def test_shared_names_ask_which_one(book):
    a = book.answer("where can I find Chris", at("Monday", "12:00"), TEACHERS)
    assert a.outcome == "clarification" and a.room_id is None
    assert a.options == ["Where is Chris Anand?", "Where is Chris Dsouza?"]
    assert book.answer("Chris", at("Monday", "12:00"), TEACHERS).outcome == "clarification"


def test_just_a_name_typed_at_the_kiosk_means_where_is_that_student(book):
    for typed in ("Riya", "riya menon", "Menon Riya", "Riya Menon.", "9900001"):
        a = book.answer(typed, at("Monday", "12:00"), TEACHERS)
        assert a is not None and a.text.startswith("Riya Menon") and a.room_id == "room:815", typed


def test_teachers_names_and_the_visitors_own_name_are_left_alone(book):
    assert book.answer("where is Dr Nisha Varghese", at("Monday", "12:00"), TEACHERS) is None  # not Sara Varghese
    assert book.answer("I want to meet Jobin Francis", at("Monday", "12:00"), TEACHERS) is None  # not Neil Francis
    assert book.answer("where is Neha", at("Monday", "12:00"), TEACHERS) is None  # Dr Neha Singhal first
    assert book.answer("where is the student Neha", at("Monday", "12:00"), TEACHERS).text.startswith("P R Neha")
    assert book.answer("where is P R Neha", at("Monday", "12:00"), TEACHERS).text.startswith("P R Neha")  # whole name
    assert book.answer("my name is Diya, where is room 815", at("Monday", "12:00"), TEACHERS) is None
    assert book.answer("I want to meet the dean", at("Monday", "12:00"), TEACHERS) is None  # "Shah Meet"
    assert book.answer("thanks Riya", at("Monday", "12:00"), TEACHERS) is None  # a name, but no question
    assert book.answer("Neha", at("Monday", "12:00"), TEACHERS) is None  # a teacher's name too: Dr Neha Singhal first
    assert book.answer("where is Dr Ashwini Patil?", at("Monday", "12:00"), TEACHERS) is None  # not Rohan Patil
    assert book.answer("where is Dr Patil", at("Monday", "12:00"), TEACHERS) is None
    assert book.answer("where is Patil?", at("Monday", "12:00"), TEACHERS).text.startswith("Rohan Patil")


def test_kiosk_answers_where_is_a_student_with_a_route(settings, voice_memory):
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        out = c.post("/api/turn", json={"session_id": "s1", "text": "Where is Riya Menon?"}).json()
        turn = out["turn"]
        assert turn["answered_by"] == "kiosk_students" and turn["outcome"] == "answered"
        assert turn["answer"].startswith("Riya Menon is a 5th semester MSc AIML student.")
        assert [r["place_id"] for r in out["routes"]] == [turn["room_ids"][0]]
        assert "@" not in turn["answer"]
        # a teacher's question still goes to the receptionist service's answer
        out = c.post("/api/turn", json={"session_id": "s1", "text": "where is Dr Nisha Varghese"}).json()
        assert out["turn"].get("answered_by") != "kiosk_students" and "874" in out["turn"]["answer"]
