"""A visitor in Kannada, and the receptionist being away: whole turns through the receptionist (scripted rag-core,
fake translator, no models)."""

import re

import pytest

from tests.conftest import DEEPA, NISHA, ROOM_874, ScriptedRag, result
from tests.test_i18n import Fake
from voice_memory.i18n import phrases
from voice_memory.i18n.interpreter import Interpreter
from voice_memory.names import NameMatcher
from voice_memory.reception import Coordinator, ReceptionContext
from voice_memory.receptionist import Receptionist
from voice_memory.speech.stt import TextSTT
from voice_memory.speech.tts import NoTTS, Speaker

ESCALATE = result("I'm sorry, I can't verify that. Please check with the receptionist at the desk.", intent="contact_info",
                  escalate=True, reason="not_in_kb", confidence=0.2)
RULES = [
    (r"where is Dr Nisha Varghese's (cabin|office)",
     result("Dr Nisha Varghese's office is room 874, Central Block, Eighth Floor, here on this floor.", entities=[NISHA])),
    (r"phone", ESCALATE),
    (r"talk to (a|someone|the receptionist)", result("Of course. Please speak to the receptionist at the desk, who will be happy "
                                                     "to help you.", intent="escalate_to_human", escalate=True,
                                                     reason="user_requested")),
    (r"^hello", result("Hello, and welcome.", intent="greeting")),
]

KN_WHERE = "ಡಾ. ನಿಶಾ ವರ್ಗೀಸ್ ಅವರ ಕ್ಯಾಬಿನ್ ಎಲ್ಲಿದೆ?"
TABLE = {
    ("kn", "en", "ಡಾ 9001 ಅವರ ಕ್ಯಾಬಿನ್ ಎಲ್ಲಿದೆ?"): ["Where is Dr 9001's cabin?"],
    ("kn", "en", "ನನಗೆ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಜೊತೆ ಮಾತನಾಡಬೇಕು?"): ["I want to talk to the receptionist."],
}


@pytest.fixture
def desk(settings, kb):
    from voice_memory.i18n.interpreter import Interpreter as I

    matcher = NameMatcher.from_kb(kb, auto_min=88, ask_min=80, margin=8, max_options=3)
    interp = I(settings.language, Fake({
        **TABLE,
        ("en", "kn", "Dr 9001's office is room 7001, Central Block, Eighth Floor, here on this floor."): [
            "ಡಾ. 9001 ಅವರ ಕಚೇರಿ ಕೊಠಡಿ 7001ರಲ್ಲಿದೆ, ಸೆಂಟ್ರಲ್ ಬ್ಲಾಕ್, ಎಂಟನೇ ಮಹಡಿ, ಇದೇ ಮಹಡಿಯಲ್ಲಿ."],
    }), matcher=matcher, names=[p.name for p in kb.people.values()])
    d = Receptionist(settings, kb=kb, rag=ScriptedRag(RULES), stt=TextSTT(), tts=Speaker(NoTTS(), settings.speech),
                     interpreter=interp)
    d.rag_stub = d.rag
    return d


def away(room="874", reachable=True, back="2026-12-18", reason="leave", coordinator=True):
    return ReceptionContext(available=False, reason=reason, back=back,
                            coordinator=Coordinator(name="Dr Deepa V Jose", room=room, reachable=reachable) if coordinator else None)


# ----------------------------------------------------------------------------- a visitor in Kannada


def test_a_kannada_question_gets_a_kannada_answer(desk):
    turn = desk.handle_text("k", KN_WHERE, speak=False)
    assert desk.rag.calls[-1][0] == "Where is Dr Nisha Varghese's cabin?"   # rag-core never sees Kannada
    assert turn.language == "kn" and turn.language_name == "Kannada" and turn.translation == "full"
    assert turn.transcript == KN_WHERE and turn.answer_en.startswith("Dr Nisha Varghese's office is room 874")
    assert "874" in turn.answer and "Nisha Varghese" in turn.answer and re.search(r"[ಀ-೿]", turn.answer)
    assert turn.outcome == "answered" and turn.intent == "find_person"
    assert any(e.get("canonical_id") == "faculty:nisha-varghese" for e in turn.entities)


def test_english_is_exactly_as_before(desk):
    turn = desk.handle_text("e", "where is Dr Nisha Varghese's cabin?", speak=False)
    assert turn.language == "en" and turn.answer_en is None and turn.translation is None
    assert turn.answer.startswith("Dr Nisha Varghese's office is room 874")


def test_the_language_follows_the_visitor_and_comes_back_to_english(desk):
    assert desk.handle_text("k", KN_WHERE, speak=False).language == "kn"
    assert desk.handle_text("k", "hello", speak=False).language == "kn"            # a short Latin reply: the same language
    assert desk.handle_text("k", "where is Dr Nisha Varghese's cabin?", speak=False).language == "en"


def test_an_unsupported_script_gets_the_list_of_languages(desk):
    turn = desk.handle_text("b", "নিশা ম্যামের রুম কোথায়", speak=False)
    assert "Kannada" in turn.answer and desk.rag.calls == []


def test_a_language_with_no_translator_fails_politely(settings, kb):
    from voice_memory.i18n.translate import NoTranslator

    d = Receptionist(settings, kb=kb, rag=ScriptedRag(RULES), stt=TextSTT(), tts=Speaker(NoTTS(), settings.speech),
                     interpreter=Interpreter(settings.language, NoTranslator()))
    turn = d.handle_text("k", KN_WHERE, speak=False)
    assert turn.language == "kn" and turn.escalate and turn.escalate_reason == "translation_failed"
    assert turn.answer == phrases.PHRASES["cannot_translate"]["kn"] and d.rag.calls == []


def test_the_visitors_language_is_logged_for_analytics(desk, settings):
    import json

    desk.handle_text("k", KN_WHERE, speak=False)
    rec = json.loads(settings.metrics.turn_log.read_text(encoding="utf-8").splitlines()[-1])
    assert rec["language"] == "kn" and rec["question"] == "Where is Dr Nisha Varghese's cabin?"


# ----------------------------------------------------------------------------- the receptionist is away


def test_when_the_receptionist_is_away_the_visitor_is_told_and_pointed_to_the_coordinator(desk):
    turn = desk.handle_text("k", "what is Dr Nisha Varghese's phone number?", speak=False, reception=away())
    assert turn.escalate and turn.reception_away is True
    assert "The receptionist is on leave. They will be back on 18-12-2026." in turn.answer
    assert "You can meet Dr Deepa V Jose, the programme coordinator, in room 874." in turn.answer
    assert turn.speech.endswith("Would you like me to tell Dr Deepa V Jose that you are coming?")
    assert turn.options == ["Talk to the programme coordinator", "Ask another question"]
    assert "room:874" in turn.room_ids and turn.ticket is None


def test_saying_yes_tells_the_coordinator_and_shows_the_way(desk):
    ctx = away()
    desk.handle_text("k", "what is Dr Nisha Varghese's phone number?", speak=False, reception=ctx)
    turn = desk.handle_text("k", "yes please", speak=False, reception=ctx)
    assert turn.outcome == "handoff" and turn.handoff_to == "coordinator" and turn.room_ids == ["room:874"]
    assert turn.answer.endswith("in room 874.") and "know you are coming" not in turn.answer  # no claim that the coordinator was emailed
    assert turn.ticket.reason == "coordinator:not_in_kb"


def test_asking_for_the_receptionist_while_away_does_not_send_them_to_the_desk(desk):
    turn = desk.handle_text("k", "I want to talk to the receptionist", speak=False, reception=away())
    assert "speak to the receptionist at the desk" not in turn.answer
    assert turn.answer.startswith("The receptionist is on leave.") and "Dr Deepa V Jose" in turn.answer
    assert turn.handoff_to == "coordinator" and turn.ticket.reason == "coordinator:user_requested"
    assert turn.room_ids == ["room:874"] and turn.outcome == "handoff"
    assert turn.speech.endswith("in room 874.")  # the kiosk adds that the receptionist was emailed


def test_no_coordinator_set_says_to_wait_or_ask_at_the_desk(desk):
    turn = desk.handle_text("k", "what is Dr Nisha Varghese's phone number?", speak=False,
                            reception=away(coordinator=False, reason="unavailable", back=None))
    assert "The receptionist is not available right now." in turn.answer
    assert "Please wait here, or ask at the front desk." in turn.answer
    assert turn.options == ["Ask another question"] and "They will be back" not in turn.answer


def test_a_coordinator_with_no_email_is_named_but_not_claimed_to_be_told(desk):
    ctx = away(reachable=False)
    turn = desk.handle_text("k", "what is Dr Nisha Varghese's phone number?", speak=False, reception=ctx)
    assert "You can meet Dr Deepa V Jose" in turn.answer and turn.options == ["Ask another question"]
    asked = desk.handle_text("k", "I want to talk to the receptionist", speak=False, reception=ctx)
    assert "know you are coming" not in asked.speech and asked.handoff_to == "coordinator"


def test_answers_that_work_are_not_touched_by_the_receptionist_being_away(desk):
    turn = desk.handle_text("k", "where is Dr Nisha Varghese's cabin?", speak=False, reception=away())
    assert turn.outcome == "answered" and turn.reception_away is False and "on leave" not in turn.answer


def test_the_away_message_is_in_the_visitors_language(desk):
    turn = desk.handle_text("k", KN_WHERE, speak=False, reception=away())  # an answered question: language only
    assert turn.language == "kn"
    kn = desk.handle_text("k", "ನನಗೆ ರಿಸೆಪ್ಷನಿಸ್ಟ್ ಜೊತೆ ಮಾತನಾಡಬೇಕು?", speak=False, reception=away())
    assert kn.language == "kn" and kn.handoff_to == "coordinator"
    assert phrases.PHRASES["away_leave"]["kn"] in kn.answer and phrases.PHRASES["away_back"]["kn"].split("{")[0] in kn.answer
    assert "18-12-2026" in kn.answer and "Deepa V Jose" in kn.answer and re.search(r"874", kn.answer)
    assert not re.search(r"\bon leave\b", kn.answer)  # no English left over


def test_the_button_while_away(desk):
    reply = desk.press_receptionist_button("k", reception=away(), language="kn")
    assert reply.handoff_to == "coordinator" and reply.room_id == "room:874" and reply.reason == "coordinator:visitor_button"
    assert reply.language == "kn" and phrases.PHRASES["away_leave"]["kn"] in reply.message  # who is away, in Kannada


def test_the_button_with_the_receptionist_at_the_desk_is_as_before(desk, settings):
    reply = desk.press_receptionist_button("k", reception=None, language=None)
    assert reply.handoff_to == "receptionist" and reply.reason == "visitor_button" and reply.room_id is None
    assert reply.message == settings.handoff.confirmed_message


def test_the_away_state_can_be_over(desk):
    ctx = ReceptionContext(available=True)
    turn = desk.handle_text("k", "what is Dr Nisha Varghese's phone number?", speak=False, reception=ctx)
    assert turn.options == ["Talk to the receptionist", "Ask another question"] and turn.reception_away is False


# ----------------------------------------------------------------------------- the coordinator may be busy


def busy_ctx(kind="class", until="11:45"):
    from voice_memory.reception import Busy

    return ReceptionContext(available=False, reason="leave", back="2026-12-18", coordinator=Coordinator(
        name="Dr Cynthia T", room="876", reachable=True, busy=Busy(kind=kind, until=until)))


def test_a_coordinator_in_class_is_said_to_be_so(desk):
    turn = desk.handle_text("k", "I want to talk to the receptionist", speak=False, reception=busy_ctx())
    assert "You can meet Dr Cynthia T, the programme coordinator, in room 876." in turn.answer
    assert "Dr Cynthia T is in a class until 11:45 am. Please wait a little, or come back after that." in turn.answer


@pytest.mark.parametrize("kind,text", [("meeting", "is in a meeting until 3:30 pm."), ("out", "is out of the office until 3:30 pm.")])
def test_other_reasons_to_be_busy(desk, kind, text):
    turn = desk.handle_text("k", "I want to talk to the receptionist", speak=False, reception=busy_ctx(kind, "15:30"))
    assert f"Dr Cynthia T {text}" in turn.answer


def test_a_coordinator_on_leave_sends_the_visitor_to_the_desk(desk):
    turn = desk.handle_text("k", "I want to talk to the receptionist", speak=False, reception=busy_ctx("leave", None))
    assert "Dr Cynthia T is on leave today. Please wait here, or ask at the front desk." in turn.answer


def test_the_busy_sentence_is_in_the_visitors_language_with_the_time_written_by_us(desk):
    from voice_memory.reception import away_text

    kn = desk.interp.say(away_text(busy_ctx("class", "13:45")), "kn")
    assert "ಮಧ್ಯಾಹ್ನ 1:45" in kn.text and "ತರಗತಿಯಲ್ಲಿದ್ದಾರೆ" in kn.text and "Cynthia T" in kn.text
    assert kn.complete and not re.search(r"\b(class|until|wait)\b", kn.text)  # nothing left in English
