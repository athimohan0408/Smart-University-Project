from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

from kiosk_ui.free_rooms import RoomBook, asks_free_room
from kiosk_ui.server import create_app
from kiosk_ui.students import StudentBook

MON = datetime(2026, 11, 30)  # a Monday


def at(day: int, hh: int, mm: int = 0) -> datetime:
    return MON + timedelta(days=day, hours=hh, minutes=mm)


def write_workbook(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rooms"
    ws.append(["Room No", "Room Name", "Type", "Programme", "Semester", "Section"])
    ws.append([808, "MCA classroom, semester 5, section A", "Classroom", "MCA", 5, "A"])
    ws.append([809, "MCA classroom, semester 5, section B", "Classroom", "MCA", 5, "B"])
    ws.append([810, "Placement Office", "Office", None, None, None])
    ws.append([811, "MCA Lab", "Laboratory", "MCA", None, None])
    ws.append([815, "MSc AIML classroom, semester 5", "Classroom", "MSc AIML", 5, None])
    wb.save(path)
    return path


def slot(day, start, end, prog, sem, section, code, lab=False):
    return {"day": day, "start_time": start, "end_time": end, "programme": prog, "semester": sem, "section": section,
            "subject_code": code, "is_lab": lab, "raw": f"{start} - {sem} {prog} {section or ''} {code}"}


def write_faculty(path: Path) -> Path:
    path.write_text(json.dumps({"faculty": [{"id": "t1", "full_name": "T One", "timetable": [
        slot("Monday", "09:45", "11:45", "MCA", 5, "A", "AMI"),            # 808
        slot("Monday", "09:45", "10:45", "MCA", 5, "B", "DSA", lab=True),  # 809 and the lab
        slot("Monday", "11:45", "12:45", "MCA", 5, None, "NDM"),           # both sections' rooms
        slot("Tuesday", "07:30", "09:00", "MSAIM", 5, None, "ADA"),        # elective: the MCA Lab, not 815
        slot("Tuesday", "07:30", "09:00", "BCA", 3, "A", "OS"),            # a class not on this floor: no room
    ]}]}), encoding="utf-8")
    return path


@pytest.fixture
def book(tmp_path) -> RoomBook:
    faculty = write_faculty(tmp_path / "faculty.json")
    students = StudentBook.load(Path(__file__).resolve().parents[1] / "data" / "students.example.yaml", faculty)
    return RoomBook.load(write_workbook(tmp_path / "wb.xlsx"), faculty, students)


def test_only_classrooms_and_labs_are_rooms(book):
    assert [r.number for r in book.rooms] == ["808", "809", "811", "815"]  # not the placement office


def test_free_now_lists_rooms_with_until_when(book):
    a = book.answer("is there any free classroom for group study", at(0, 10, 0))
    assert "room 815 is free until classes end at 5 pm" in a.text
    assert "808" not in a.text.split(";")[0] and "check at the door" in a.text
    assert a.room_id == "room:815"


def test_a_lab_session_also_takes_the_lab_and_a_whole_class_session_every_section(book):
    assert "room 811" not in book.answer("free rooms now", at(0, 10, 0)).text  # 5 MCA B's lab
    a = book.answer("any empty room now", at(0, 12, 0))
    assert "808" not in a.text and "809" not in a.text  # 5 MCA, no section: both rooms


def test_one_room_yes_or_no(book):
    a = book.answer("is room 808 free", at(0, 10, 0))
    assert a.text.startswith("No") and "5 MCA A" in a.text and "until 12:45 pm" in a.text  # then 5 MCA, back to back
    a = book.answer("can we use room 815", at(0, 10, 0))
    assert a.text.startswith("Yes") and a.room_id == "room:815"
    a = book.answer("is room 808 free", at(0, 10, 0) .replace(hour=13))
    assert a.text.startswith("Yes")


def test_electives_use_their_own_room(book):
    a = book.answer("is room 815 free", at(1, 8, 0))
    assert a.text.startswith("Yes")  # the class is at ADA in the MCA Lab
    assert book.answer("is the MCA lab free", at(1, 8, 0)).text.startswith("No")


def test_a_time_later_today_or_tomorrow(book):
    a = book.answer("free classroom at 10 am", at(0, 8, 0))
    assert "at 10 am" in a.text and "room 815" in a.text
    assert "Sunday" in book.answer("any free room tomorrow", at(5, 9, 0)).text


def test_outside_class_hours_and_non_classrooms_claim_nothing(book):
    assert "Outside those hours" in book.answer("any free room now", at(0, 19, 0)).text
    assert book.answer("any free room now", at(0, 19, 0)).room_id is None
    assert "isn't a classroom" in book.answer("is room 874 free", at(0, 10, 0)).text


def test_a_closed_room_is_never_free(book):
    closed = type("C", (), {"reason": "being painted"})()
    a = book.answer("free classrooms", at(0, 10, 0), closed=lambda r: closed if r.number == "815" else None)
    assert "815" not in a.text and "or is closed" in a.text
    a = book.answer("is room 815 free", at(0, 10, 0), closed=lambda r: closed if r.number == "815" else None)
    assert "closed: being painted" in a.text


def test_what_counts_as_asking():
    assert asks_free_room("is there any free classroom")
    assert asks_free_room("we need a place to study for our group")
    assert asks_free_room("group study room please")
    assert not asks_free_room("is Dr Nisha Varghese free now")
    assert not asks_free_room("is the wifi free")


def test_kiosk_answers_free_room_questions(settings, voice_memory):
    write_workbook(settings.admin.timetable_file)
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        out = c.post("/api/turn", json={"session_id": "s1", "text": "is room 811 free?"}).json()
        assert out["turn"]["answered_by"] == "kiosk_free_rooms"
        if "MCA Lab, room 811" not in out["turn"]["answer"]:  # the real clock: a Sunday or after class hours
            assert "Sunday" in out["turn"]["answer"] or "Outside those hours" in out["turn"]["answer"]
        else:
            assert [r["place_id"] for r in out["routes"]] == ["room:811"]
        out = c.post("/api/turn", json={"session_id": "s1", "text": "where is Dr Nisha Varghese"}).json()
        assert out["turn"].get("answered_by") != "kiosk_free_rooms"
