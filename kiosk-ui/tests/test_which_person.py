"""'What other subjects does she teach?' right after an answer naming several faculty: the kiosk asks which one."""

from __future__ import annotations

import json

import httpx
import pytest
from fastapi.testclient import TestClient

from kiosk_ui.directory import FacultyDirectory
from kiosk_ui.server import create_app

DSA = ("Data Structures and Algorithms (DSA) is taught by 5 faculty: Dr Binayak Dutta, Dr Sridevi R, Dr Kavitha R, "
       "Dr Smera C and Dr Vijay Arputharaj J.")
PEOPLE = [("binayak-dutta", "Binayak Dutta", "Male"), ("sridevi-r", "Sridevi R", "Female"),
          ("kavitha-r", "Kavitha R", "Female"), ("smera-c", "Smera C", "Female"),
          ("vijay-arputharaj-j", "Vijay Arputharaj J", "Male")]


def write_faculty(path):
    path.write_text(json.dumps({"faculty": [{"id": i, "title": "Dr", "full_name": n, "gender": g, "location": {}}
                                            for i, n, g in PEOPLE]}), encoding="utf-8")
    return path


@pytest.fixture
def directory(tmp_path) -> FacultyDirectory:
    return FacultyDirectory.load(write_faculty(tmp_path / "faculty.json"))


def answered(text):
    return {"outcome": "answered", "answer": text, "escalate": False}


def unresolved(question):
    return {"outcome": "escalated", "escalate": True, "question": question, "answer": "I can't verify that."}


def test_the_people_an_answer_named_in_order(directory):
    assert directory.people_in_answer(answered(DSA)) == [f"faculty:{i}" for i, _, _ in PEOPLE]
    assert directory.people_in_answer({"outcome": "escalated", "answer": DSA}) == []


def test_she_keeps_the_women_and_fills_in_each_name(directory):
    last = directory.people_in_answer(answered(DSA))
    text, options = directory.which_person(unresolved("what other subjects does she teach"), last)
    assert text == "Which one do you mean: Dr Sridevi R, Dr Kavitha R or Dr Smera C?"
    assert options == ["What other subjects does Dr Sridevi R teach", "What other subjects does Dr Kavitha R teach",
                       "What other subjects does Dr Smera C teach"]
    text, options = directory.which_person(unresolved("where is his office?"), last)
    assert text == "Which one do you mean: Dr Binayak Dutta or Dr Vijay Arputharaj J?"
    assert options[0] == "Where is Dr Binayak Dutta's office?"
    _, options = directory.which_person(unresolved("can I meet her now"), last)
    assert options[1] == "Can I meet Dr Kavitha R now"  # "her" as the object, not "Dr Kavitha R's now"
    _, options = directory.which_person(unresolved("where is her cabin"), last)
    assert options[0] == "Where is Dr Sridevi R's cabin"


def test_one_left_is_asked_as_did_you_mean(directory):
    text, options = directory.which_person(unresolved("what does she teach"), ["faculty:kavitha-r", "faculty:binayak-dutta"])
    assert text == "Do you mean Dr Kavitha R?" and options == ["What does Dr Kavitha R teach"]


def test_nothing_to_ask(directory):
    last = directory.people_in_answer(answered(DSA))
    assert directory.which_person(answered("Dr Kavitha R teaches DSA, SP, ML and PP."), last) is None  # it was answered
    assert directory.which_person(unresolved("what is the fee for MCA"), last) is None  # no pronoun
    assert directory.which_person(unresolved("what does she teach"), []) is None  # nobody named before
    assert directory.which_person(unresolved("what is her phone number"), ["faculty:kavitha-r"]) is None  # one: resolved


def test_through_the_kiosk(settings, tmp_path):
    write_faculty(settings.kb.faculty_json)

    def handler(request: httpx.Request) -> httpx.Response:
        text = json.loads(request.content).get("text", "")
        base = {"session_id": "s1", "turn_id": "t", "transcript": text, "question": text, "speech": "", "entities": [],
                "room_ids": [], "options": [], "ticket": None, "latency_ms": {}, "audio_wav_base64": None}
        if "who teaches dsa" in text.casefold():
            return httpx.Response(200, json={**base, "answer": DSA, "outcome": "answered", "escalate": False,
                                             "escalate_reason": None, "intent": "find_by_subject"})
        return httpx.Response(200, json={**base, "answer": "I'm sorry, I can't verify that.", "outcome": "escalated",
                                         "escalate": True, "escalate_reason": "not_in_kb", "intent": "schedule_query"})

    with TestClient(create_app(settings, transport=httpx.MockTransport(handler))) as c:
        ask = lambda q, sid="s1": c.post("/api/turn", json={"session_id": sid, "text": q}).json()["turn"]  # noqa: E731
        ask("who teaches DSA")
        turn = ask("what other subjects does she teach")
        assert turn["outcome"] == "clarification" and turn["answered_by"] == "kiosk_which_person"
        assert turn["options"][1] == "What other subjects does Dr Kavitha R teach"
        assert ask("what other subjects does she teach", "other-visitor")["outcome"] == "escalated"  # not their answer
        c.post("/api/session/reset", json={"session_id": "s1"})
        assert ask("what other subjects does she teach")["outcome"] == "escalated"  # a new visitor: forgotten
