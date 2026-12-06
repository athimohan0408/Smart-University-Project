"""Class announcements, lost and found, and classrooms the office opens for use."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from kiosk_ui.free_rooms import RoomBook
from kiosk_ui.notices import (announcements_answer, asks_announcements, asks_lost_found, audiences, floor_classes,
                              lost_found_answer, named_classes)
from kiosk_ui.server import create_app
from test_free_rooms import at, book, write_workbook  # noqa: F401 - the fixture

TODAY = date(2026, 12, 5)


def room(number, programme=None, semester=None, section=None, lab=False):
    return NS(number=number, programme=programme, semester=semester, section=section, lab=lab)


CLASSES = floor_classes([room("808", "MCA", 5, "A"), room("809", "MCA", 5, "B"), room("811", "MCA", lab=True),
                         room("812", "MCA", 2, "A"), room("814", "MSAIM", 2), room("815", "MSAIM", 5)])


def ann(text, audience=None):
    return NS(text=text, audience=audience)


# ---------- which class ----------

def test_the_floors_classes_and_who_an_announcement_can_be_for():
    assert [c.label for c in CLASSES] == ["5 MCA A", "5 MCA B", "2 MCA A", "2 MSc AIML", "5 MSc AIML"]  # not the lab
    assert audiences(CLASSES) == ["MCA", "MSc AIML", "5 MCA A", "5 MCA B", "2 MCA A", "2 MSc AIML", "5 MSc AIML"]


@pytest.mark.parametrize("question, labels", [
    ("any announcements for 5 MSc AIML", ["5 MSc AIML"]),
    ("notices for fifth semester msc ai and ml", ["5 MSc AIML"]),
    ("announcements for MSAIM 2nd sem", ["2 MSc AIML"]),
    ("any notice for 5th sem MCA section B", ["5 MCA B"]),
    ("notices for 5 mca", ["5 MCA A", "5 MCA B"]),
    ("any announcement for MCA", ["5 MCA A", "5 MCA B", "2 MCA A"]),
    ("announcements for room 815", ["5 MSc AIML"]),
])
def test_naming_a_class(question, labels):
    found, _ = named_classes(question, CLASSES)
    assert [c.label for c in found] == labels


def test_a_class_not_on_this_floor_or_none_at_all():
    assert named_classes("notices for 3 BCA A", CLASSES) == ([], "3 BCA A")
    assert named_classes("any announcements today", CLASSES) == ([], None)


# ---------- announcements ----------

CURRENT = [ann("The library closes at 4 pm today."), ann("ADA lab test on Monday in 811.", "5 MSc AIML"),
           ann("Seminar at 2 pm in the hall.", "MCA"), ann("2 MCA A: bring your records.", "2 MCA A")]


def test_a_classes_announcements_and_the_ones_for_everyone():
    text = announcements_answer("any announcements for 5 MSc AIML?", CURRENT, CLASSES)
    assert text.startswith("For 5 MSc AIML: ADA lab test on Monday in 811.")
    assert "For everyone: The library closes" in text
    assert "Seminar" not in text and "records" not in text  # other classes' notices


def test_a_programme_wide_announcement_reaches_each_of_its_classes():
    text = announcements_answer("notices for 2 MCA A", CURRENT, CLASSES)
    assert "Seminar at 2 pm" in text and "bring your records" in text and "ADA" not in text


def test_a_room_number_names_its_class():
    assert announcements_answer("announcements for room 815", CURRENT, CLASSES).startswith("For 5 MSc AIML (room 815):")


def test_nothing_for_that_class():
    text = announcements_answer("any notices for 2 MSc AIML", [ann("ADA test", "5 MSc AIML")], CLASSES)
    assert text == "There are no announcements for 2 MSc AIML right now."


def test_without_a_class_everything_grouped():
    text = announcements_answer("any announcements?", CURRENT, CLASSES)
    assert text.startswith("For everyone: The library") and "For 5 MSc AIML: ADA" in text and "For MCA: Seminar" in text
    assert "no announcements" in announcements_answer("any announcements?", [], CLASSES)


def test_a_class_not_on_this_floor_is_told_so():
    text = announcements_answer("announcements for 3 BCA A", CURRENT, CLASSES)
    assert "not for 3 BCA A" in text and "For everyone: The library" in text and "ADA" not in text


def test_what_counts_as_asking_for_announcements():
    assert asks_announcements("any announcements for my class")
    assert asks_announcements("are there any notices for 5 MCA A")
    assert asks_announcements("any updates for MSc AIML")
    assert not asks_announcements("where is the notice board")
    assert not asks_announcements("where is room 815")


# ---------- lost and found ----------

def item(name, found_at=None, days_ago=0, collect="the receptionist at the desk"):
    return NS(item=name, found_at=found_at, found_on=TODAY - timedelta(days=days_ago), collect_from=collect)


LIST = [item("blue steel water bottle", "room 812"), item("black Samsung phone", "near the north lift", 1),
        item("HP laptop charger", None, 3, "the department office")]


def test_a_lost_thing_that_was_handed_in():
    text = lost_found_answer("I lost my water bottle", LIST, TODAY)
    assert text.startswith("Yes, the office has a blue steel water bottle, found in room 812 today.")
    assert "collect it from the receptionist at the desk" in text and "charger" not in text


def test_other_words_for_the_same_thing():
    text = lost_found_answer("has anyone found my mobile?", LIST, TODAY)
    assert "black Samsung phone, found near the north lift yesterday" in text
    assert "laptop charger" in lost_found_answer("I left my adapter in the lab", LIST, TODAY)


def test_a_colour_alone_matches_nothing():
    text = lost_found_answer("I lost my black wallet", LIST, TODAY)
    assert text.startswith("Nothing like that has been handed in") and "Items handed in so far" in text


def test_the_whole_list_and_an_empty_one():
    text = lost_found_answer("lost and found", LIST, TODAY)
    assert text.startswith("Lost and found has a blue steel water bottle") and "the department office" in text
    assert text.count(", found") == 3
    assert lost_found_answer("lost and found", [], TODAY).startswith("Nothing is waiting in lost and found")


def test_someone_who_found_something_is_asked_to_hand_it_in():
    assert lost_found_answer("I found a wallet near the lift", LIST, TODAY).startswith("Thank you! Please hand it in")


def test_what_counts_as_lost_and_found():
    for q in ("I lost my phone", "lost and found", "has anybody found an umbrella", "I misplaced my ID card",
              "I left my bag in room 812", "I found a wallet", "can't find my keys"):
        assert asks_lost_found(q), q
    for q in ("I'm lost", "I lost my way to room 815", "how do I get to the lift", "where is Dr Nisha Varghese",
              "I forgot my password"):
        assert not asks_lost_found(q), q


# ---------- classrooms opened by the office ----------

def opening(audience="anyone", start="09:00", end="12:00", note=None):
    return NS(audience=audience, start=start, end=end, note=note)


def test_an_opened_room_is_free_even_with_a_class_on_the_timetable(book):  # noqa: F811
    o = opening(note="the 5 MCA A class is cancelled")
    opened = lambda r, day, hhmm: o if r.number == "808" else None  # noqa: E731
    a = book.answer("is room 808 free", at(0, 10, 0), opened=opened)
    assert a.text.startswith("Yes, the department office has made room 808 available right now, until 12 pm")
    assert "cancelled" in a.text and a.room_id == "room:808"
    a = book.answer("any free classroom for group study", at(0, 10, 0), opened=opened)
    assert "room 808 is open until 12 pm: the department office has made it available" in a.text
    assert "room 815 is free" in a.text


def test_an_opening_for_teachers_isnt_offered_to_students(book):  # noqa: F811
    opened = lambda r, day, hhmm: opening("teachers") if r.number == "808" else None  # noqa: E731
    a = book.answer("free classroom for group study", at(0, 10, 0), opened=opened)
    assert "room 808 is open" not in a.text and "also opened room 808 for teachers until 12 pm" in a.text
    a = book.answer("I need a free classroom to take an extra class, I'm a teacher", at(0, 10, 0), opened=opened)
    assert "room 808 is open until 12 pm" in a.text and "to teach" in a.text
    a = book.answer("is room 808 free", at(0, 10, 0), opened=opened)
    assert "for teachers only" in a.text


def test_a_closed_room_stays_closed_and_openings_outside_class_hours_are_said(book):  # noqa: F811
    closed = NS(reason="being painted")
    a = book.answer("is room 808 free", at(0, 10, 0), closed=lambda r: closed if r.number == "808" else None,
                    opened=lambda r, day, hhmm: opening())
    assert "closed: being painted" in a.text
    assert "Outside those hours" in book.answer("any free room now", at(0, 18, 0), opened=lambda r, d, t: None).text
    late = lambda r, day, hhmm: opening(start="17:00", end="19:00") if r.number == "815" else None  # noqa: E731
    a = book.answer("any free room now", at(0, 18, 0), opened=late)
    assert "has made room 815 available right now" in a.text and a.room_id == "room:815"


def test_an_opening_is_for_its_own_date(book):  # noqa: F811
    seen = []
    book.answer("free classroom tomorrow at 10 am", at(0, 8, 0), opened=lambda r, day, hhmm: seen.append((day, hhmm)))
    assert {s for s in seen} == {(at(1, 0).date(), "10:00")}


# ---------- through the kiosk and the admin dashboard ----------

@pytest.fixture
def kiosk(settings, voice_memory):
    write_workbook(settings.admin.timetable_file)
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        r = c.post("/api/admin/setup", json={"username": "office", "name": "CS Office", "password": "correct horse"})
        assert r.status_code == 200
        yield c


def ask(c, text):
    return c.post("/api/turn", json={"session_id": "s1", "text": text}).json()["turn"]


def test_class_announcements_end_to_end(kiosk):
    assert kiosk.get("/api/admin/classes").json()["audiences"] == ["MCA", "MSc AIML", "5 MCA A", "5 MCA B", "5 MSc AIML"]
    r = kiosk.post("/api/admin/announcements", json={"text": "ADA lab test on Monday.", "audience": "5 msc aiml"})
    assert r.status_code == 200 and r.json()["audience"] == "5 MSc AIML"  # as the dashboard spells it
    assert kiosk.post("/api/admin/announcements", json={"text": "x", "audience": "3 BCA A"}).status_code == 422
    kiosk.post("/api/admin/announcements", json={"text": "The library closes at 4 pm."})
    assert {(a["audience"], a["text"]) for a in kiosk.get("/api/announcements").json()} == {
        ("5 MSc AIML", "ADA lab test on Monday."), (None, "The library closes at 4 pm.")}
    turn = ask(kiosk, "any announcements for 5 MSc AIML?")
    assert turn["answered_by"] == "kiosk_announcements" and turn["answer"].startswith("For 5 MSc AIML: ADA lab test")
    assert "ADA" not in ask(kiosk, "any notices for 5 MCA A")["answer"]


def test_lost_and_found_end_to_end(kiosk):
    r = kiosk.post("/api/admin/lost-found", json={"item": "blue water bottle", "found_at": "room 812"})
    assert r.status_code == 200 and r.json()["collect_from"] == "the receptionist at the desk"
    turn = ask(kiosk, "I lost my water bottle")
    assert turn["answered_by"] == "kiosk_lost_found" and turn["answer"].startswith("Yes, the office has a blue water")
    kiosk.put(f"/api/admin/lost-found/{r.json()['id']}/claimed", json={"claimed": True})
    assert ask(kiosk, "I lost my water bottle")["answer"].startswith("Nothing like that")  # collected: off the kiosk
    assert kiosk.get("/api/admin/lost-found").json()[0]["claimed_on"] is not None  # still on the office's list
    assert kiosk.delete(f"/api/admin/lost-found/{r.json()['id']}").status_code == 200
    assert kiosk.get("/api/admin/lost-found").json() == []


def test_opening_a_classroom_end_to_end(kiosk):
    today = date.today().isoformat()
    body = {"room": "811", "day": today, "start": "00:00", "end": "23:59", "audience": "anyone", "note": "lab free"}
    r = kiosk.post("/api/admin/room-openings", json=body)
    assert r.status_code == 200 and r.json()["start"] == "00:00"
    assert kiosk.post("/api/admin/room-openings", json={**body, "room": "874"}).status_code == 422  # a cabin
    assert kiosk.post("/api/admin/room-openings", json={**body, "end": "00:00"}).status_code == 422
    turn = ask(kiosk, "is room 811 free?")
    assert turn["answered_by"] == "kiosk_free_rooms" and "department office has made the MCA Lab, room 811 available" \
        in turn["answer"]
    assert kiosk.delete(f"/api/admin/room-openings/{r.json()['id']}").status_code == 200
    assert kiosk.get("/api/admin/room-openings").json() == []


def test_only_the_office_can_change_these(settings, voice_memory):
    with TestClient(create_app(settings, transport=voice_memory)) as c:
        for path in ("/api/admin/lost-found", "/api/admin/room-openings", "/api/admin/classes"):
            assert c.get(path).status_code == 401
