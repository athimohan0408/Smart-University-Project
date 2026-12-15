"""Offline fixtures: a small KB view with real names and genders from the faculty sheet, a scripted
rag-core stand-in, and settings whose logs go to a temp folder."""

from __future__ import annotations

import re

import pytest

from voice_memory.config import load_settings
from voice_memory.kb import KBView
from voice_memory.rag_client import RagUnavailable

PEOPLE = [  # (id, display name, Gender column)
    ("faculty:nisha-varghese", "Dr Nisha Varghese", "Female"),
    ("faculty:deepa-v-jose", "Dr Deepa V Jose", "Female"),
    ("faculty:binayak-dutta", "Dr Binayak Dutta", "Male"),
    ("faculty:jossy-p-george", "Dr Jossy P George", "Male"),
    ("faculty:naived-george-eapen", "Dr Naived George Eapen", "Male"),
    ("faculty:tegil-j-john", "Dr Tegil J John", "Male"),
]


@pytest.fixture
def kb() -> KBView:
    view = KBView()
    for cid, name, gender in PEOPLE:
        view.add_person(cid, name, gender)
    view.names["room:874"] = "room 874"
    view.names["facility:lab:sample-aiml-lab"] = "Sample AIML Lab"
    view.names["event:2026-10-23:sample-python-workshop"] = "Sample Python Workshop"
    return view


SMALL_MAP = """
places:
  - {id: "facility:lift-north", label: "Lift", kind: facility, rect: [0, 0, 1, 1], near: a, aliases: ["lift", "elevator"]}
  - {id: "facility:lift-west", label: "Lift", kind: facility, rect: [0, 0, 1, 1], near: a, aliases: ["lift", "elevator"]}
  - {id: "facility:lift-south", label: "Lift", kind: facility, rect: [0, 0, 1, 1], near: a, aliases: ["lift", "elevator"]}
  - {id: "facility:stairs-north", label: "Staircase", kind: stairs, rect: [0, 0, 1, 1], near: a, aliases: ["staircase", "stairs"]}
  - {id: "facility:ccd", label: "CCD café", kind: facility, rect: [0, 0, 1, 1], near: a, aliases: ["CCD café", "CCD"]}
  - {id: "facility:faculty-washroom", label: "Faculty washroom", kind: facility, rect: [0, 0, 1, 1]}
  - {id: "room:871", label: "871", kind: room, rect: [0, 0, 1, 1], via: a}
  - {id: "room:874", label: "874", kind: room, rect: [0, 0, 1, 1], via: a}
"""


@pytest.fixture
def settings(tmp_path):
    s = load_settings()
    (tmp_path / "map.yaml").write_text(SMALL_MAP, encoding="utf-8")
    return s.model_copy(update={
        "memory": s.memory.model_copy(update={"origins_file": tmp_path / "map.yaml"}),
        "tasks": s.tasks.model_copy(update={"requests": tmp_path / "requests.jsonl"}),
        "handoff": s.handoff.model_copy(update={"tickets": tmp_path / "handoffs.jsonl"}),
        "metrics": s.metrics.model_copy(update={"turn_log": tmp_path / "turns.jsonl", "report": tmp_path / "m.md"}),
        "stt": s.stt.model_copy(update={"backend": "text"}),
        "tts": s.tts.model_copy(update={"backend": "none", "indic": s.tts.indic.model_copy(update={"backend": "none"})}),
        "language": s.language.model_copy(update={
            "translator": s.language.translator.model_copy(update={"backend": "none", "warmup": False}),
            "names_cache": tmp_path / "names.json", "translations_cache": tmp_path / "translations.jsonl"}),
    })


def result(answer, *, entities=(), intent="find_person", escalate=False, reason=None, confidence=0.95):
    return {
        "answer": answer, "confidence": confidence, "escalate": escalate, "escalate_reason": reason,
        "intent": intent, "intent_confidence": 0.99,
        "entities": [{"type": t, "text": text, "canonical_id": cid, "score": 1.0} for t, text, cid in entities],
        "sources": [], "latency_ms": {"total": 20.0},
    }


class ScriptedRag:
    """rag-core stand-in: the first rule whose regex matches the question answers it."""

    def __init__(self, rules):
        self.rules = rules
        self.calls: list[tuple[str, dict]] = []
        self.down = False

    def answer(self, question, context):
        self.calls.append((question, context))
        if self.down:
            raise RagUnavailable("connection refused")
        for pattern, res in self.rules:
            if re.search(pattern, question, re.I):
                return res
        return result("I'm sorry, I can't verify that. Please check with the receptionist at the desk.",
                      intent="find_room", escalate=True, reason="low_confidence", confidence=0.2)


NISHA = ("faculty", "Dr Nisha Varghese", "faculty:nisha-varghese")
DEEPA = ("faculty", "Dr Deepa V Jose", "faculty:deepa-v-jose")
BINAYAK = ("faculty", "Dr Binayak Dutta", "faculty:binayak-dutta")
ROOM_874 = ("room", "room 874", "room:874")
