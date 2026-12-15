"""Languages: detection, scripts, hand-written phrases, and the interpreter's protection of names, times and numbers
(offline: a fake translator stands in for the model)."""

import re

import pytest

from voice_memory.i18n import phrases
from voice_memory.i18n.interpreter import Interpreter
from voice_memory.i18n.languages import LANGUAGES, ascii_digits, detect, romanized_language
from voice_memory.i18n.scripts import latin_to_script, spell_letters, to_latin
from voice_memory.i18n.times import render_time
from voice_memory.names import NameMatcher

SUPPORTED = ["hi", "kn", "ml", "te", "ta"]


# ----------------------------------------------------------------------------- detection


@pytest.mark.parametrize("text,lang", [
    ("डॉ. निशा वर्गीस का कमरा कहाँ है?", "hi"), ("ಕೊಠಡಿ 874 ಎಲ್ಲಿದೆ?", "kn"), ("മുറി 874 എവിടെയാണ്?", "ml"),
    ("గది 874 ఎక్కడ ఉంది?", "te"), ("அறை 874 எங்கே இருக்கிறது?", "ta"), ("where is ಕೊಠಡಿ 874", "kn"),
])
def test_script_decides_the_language(text, lang):
    d = detect(text)
    assert d.language == lang and d.method == "script" and d.sure


@pytest.mark.parametrize("text", ["where is room 874", "yes", "ok thanks", "Dr Nisha Varghese's email?", "", "874"])
def test_english_and_bare_numbers_stay_english(text):
    assert detect(text).language == "en"


@pytest.mark.parametrize("text,lang", [
    ("nisha mam ka office kahan hai", "hi"), ("nimma office ellide", "kn"), ("avarude office evide aanu", "ml"),
    ("nisha madam room ekkada undi", "te"), ("nisha madam room enga irukku", "ta"),
])
def test_romanized_needs_unmistakable_words(text, lang):
    d = detect(text)
    assert (d.language, d.method) == (lang, "romanized")


def test_one_weak_word_is_not_enough():
    assert romanized_language("is the office open") is None
    assert romanized_language("hai") is None  # one word, and not distinctive enough on its own in a sentence of one
    assert detect("hello who is the principal").language == "en"


def test_another_indian_script_is_recognised_as_unsupported():
    d = detect("নিশা ম্যামের রুম কোথায়")
    assert d.method == "unsupported" and d.unsupported_script == "Bengali" and d.language == "en"


def test_indian_digits_become_ascii():
    assert ascii_digits("कमरा ८७४") == "कमरा 874" and ascii_digits("ಕೊಠಡಿ ೮೭೪") == "ಕೊಠಡಿ 874"


# ----------------------------------------------------------------------------- scripts


@pytest.mark.parametrize("lang,word,heard", [
    ("hi", "निशा", "nisha"), ("kn", "ನಿಶಾ", "nisha"), ("ml", "നിഷ", "nisha"), ("te", "నిషా", "nisha"), ("ta", "நிஷா", "nisha"),
    ("kn", "ಬಿನಾಯಕ್", "binayak"), ("ml", "വർഗീസ്", "vargis"), ("ta", "வர்கீஸ்", "varkis"),
])
def test_scripts_read_as_sounds(lang, word, heard):
    assert to_latin(word, lang) == heard


@pytest.mark.parametrize("lang", SUPPORTED)
def test_writing_a_name_in_script_uses_that_script(lang):
    out = latin_to_script("Nisha Varghese", lang)
    assert out and not re.search(r"[A-Za-z]", out)
    assert detect(out, romanized=False).language == lang


@pytest.mark.parametrize("lang", SUPPORTED)
def test_codes_are_spelled_letter_by_letter(lang):
    spelled = spell_letters("DSA", lang)
    assert len(spelled.split()) == 3 and not re.search(r"[A-Za-z]", spelled)


def test_times_get_the_right_part_of_the_day():
    assert render_time(1, 45, "p", "kn") == "ಮಧ್ಯಾಹ್ನ 1:45"          # afternoon, not "evening"
    assert render_time(7, 30, "a", "hi") == "सुबह 7:30"
    assert render_time(5, 0, "p", "ta") == "மாலை 5:00"
    assert render_time(9, 15, "p", "te") == "రాత్రి 9:15"
    assert render_time(1, 45, "p", "en") == "1:45 pm"


# ----------------------------------------------------------------------------- the hand-written phrases


def test_every_phrase_exists_in_every_language_with_the_same_slots():
    for key, by_lang in phrases.PHRASES.items():
        assert set(by_lang) == {"en", *SUPPORTED}, key
        slots = {lang: set(re.findall(r"\{(\w+)\}", text)) for lang, text in by_lang.items()}
        assert all(s == slots["en"] for s in slots.values()), (key, slots)
        for lang in SUPPORTED:
            assert detect(by_lang[lang], romanized=False).language == lang, (key, lang)


def test_phrases_are_matched_with_their_slots_filled_in():
    m = phrases.match("You can meet Dr Ravi Kumar, the programme coordinator, in room 874.")
    assert m.key == "coord_meet_room" and m.slots == {"name": "Dr Ravi Kumar", "room": "874"}
    assert phrases.match("Would you like me to call the receptionist for you?").key == "offer_receptionist"
    assert phrases.match("Where is room 874?") is None


def test_the_english_wording_is_what_settings_use(settings):
    h = settings.handoff
    assert phrases.match(h.offer_prompt).key == "offer_receptionist"
    assert phrases.match(h.confirmed_message).key == "handoff_confirmed"
    assert phrases.match(h.declined_message).key == "handoff_declined"
    assert phrases.match(h.unavailable_message).key == "rag_unavailable"
    for label, key in ((h.option_label, "opt_receptionist"), (h.ask_again_label, "opt_ask_again"),
                       (h.coordinator_option_label, "opt_coordinator")):
        assert phrases.match(label).key == key
    assert phrases.match(h.coordinator_offer_prompt.format(name="Dr Ravi")).key == "offer_coordinator"


# ----------------------------------------------------------------------------- the interpreter, with a fake translator


class Fake:
    """Stands in for the model: answers from a table keyed (src, tgt, text); anything else is untranslatable."""

    ready = True

    def __init__(self, table):
        self.table, self.calls = table, []

    def translate(self, texts, src, tgt):
        return [self.translate_nbest([t], src, tgt, 1)[0][0] for t in texts]

    def translate_nbest(self, texts, src, tgt, n=3):
        self.calls.append((src, tgt, texts[0]))
        return [list(self.table.get((src, tgt, t), [t])) for t in texts]


@pytest.fixture
def make(settings, kb):
    def build(table, **cfg):
        language = settings.language.model_copy(update=cfg)
        matcher = NameMatcher.from_kb(kb, auto_min=88, ask_min=80, margin=8, max_options=3)
        return Interpreter(language, Fake(table), matcher=matcher, names=[p.name for p in kb.people.values()])
    return build


def test_a_name_travels_as_a_number_and_comes_back_exactly(make):
    interp = make({("en", "kn", "Dr 9001's office is room 7001."): ["ಡಾ. 9001 ಅವರ ಕಚೇರಿ ಕೊಠಡಿ 7001."]})
    said = interp.say("Dr Nisha Varghese's office is room 874.", "kn")
    assert said.complete and said.text == "ಡಾ. Nisha Varghese-ಅವರ ಕಚೇರಿ ಕೊಠಡಿ 874." or said.text.startswith("ಡಾ. Nisha Varghese")
    assert "874" in said.text and "Varghese" in said.text  # the sheet's spelling, never the model's


def test_the_same_shape_is_translated_once_for_everyone(make):
    table = {("en", "kn", "Dr 9001's office is room 7001."): ["ಡಾ. 9001 ಅವರ ಕಚೇರಿ ಕೊಠಡಿ 7001."]}
    interp = make(table)
    interp.say("Dr Nisha Varghese's office is room 874.", "kn")
    interp.say("Dr Deepa V Jose's office is room 877.", "kn")
    sentences = [c for c in interp.translator.calls if "office" in c[2]]
    assert len(sentences) == 1  # names and numbers are slots, so the skeleton is cached (names: once each, for the voice)


def test_a_time_is_written_by_us_not_the_model(make):
    skeleton = "On Friday, consultation hours are 8001 to 8002."
    interp = make({("en", "kn", skeleton): ["ಶುಕ್ರವಾರ, ಸಮಾಲೋಚನಾ ಸಮಯ 8001 ರಿಂದ 8002 ರವರೆಗೆ."]})
    said = interp.say("On Friday, consultation hours are 1:45 pm to 3:45 pm.", "kn")
    assert "ಮಧ್ಯಾಹ್ನ 1:45" in said.text and "ಮಧ್ಯಾಹ್ನ 3:45" in said.text


def test_a_list_of_names_is_one_placeholder_and_joined_in_the_language(make):
    interp = make({("en", "ta", "7001 faculty teach DSA: 9001."): ["DSA ஐ 7001 ஆசிரியர்கள் கற்பிக்கிறார்கள்: 9001."]})
    said = interp.say("5 faculty teach DSA: Dr Binayak Dutta, Dr Sridevi R and Dr Kavitha R.", "ta") if False else \
        interp.say("5 faculty teach DSA: Dr Binayak Dutta, Dr Kavitha R and Dr Tegil J John.", "ta")
    assert "மற்றும்" in said.text and "Binayak Dutta" in said.text and "Tegil J John" in said.text


def test_an_answer_that_lost_a_number_is_left_in_english_not_sent_wrong(make):
    # the model drops the room number: the checks refuse it and the sentence stays English
    interp = make({("en", "kn", "Room 7001 is here on this floor."): ["ಕೊಠಡಿ ಇಲ್ಲಿದೆ."]})
    said = interp.say("Room 874 is here on this floor.", "kn")
    assert said.complete is False and said.text == "Room 874 is here on this floor."


def test_the_next_best_alternative_is_used_when_the_first_fails(make):
    skeleton = "Room 7001 is here on this floor."
    interp = make({("en", "kn", skeleton): ["ಕೊಠಡಿ ಇಲ್ಲಿದೆ.", "ಕೊಠಡಿ 7001 ಈ ಮಹಡಿಯಲ್ಲಿದೆ."]})
    said = interp.say("Room 874 is here on this floor.", "kn")
    assert said.complete and "874" in said.text


def test_a_translation_not_in_the_language_is_refused(make):
    interp = make({("en", "hi", "Room 7001 is here on this floor."): ["Room 7001 is here on this floor, in English."]})
    assert interp.say("Room 874 is here on this floor.", "hi").complete is False


def test_english_needs_no_translation(make):
    interp = make({})
    assert interp.say("Room 874 is here.", "en").text == "Room 874 is here." and interp.translator.calls == []


def test_curated_phrases_skip_the_model(make):
    interp = make({})
    said = interp.say("Would you like me to call the receptionist for you?", "kn")
    assert said.method == "phrase" and said.text == phrases.PHRASES["offer_receptionist"]["kn"] and interp.translator.calls == []


def test_the_voice_reads_script_names_and_digits_as_words(make):
    interp = make({})
    said = interp.say("You can meet Dr Ravi Kumar, the programme coordinator, in room 874.", "hi")
    assert "Ravi" in said.text and not re.search(r"[A-Za-z]", said.speech) and not re.search(r"\d", said.speech)
    assert "आठ सात चार" in said.speech  # 874, digit by digit


def test_what_the_visitor_says_is_understood_with_names_kept(make):
    table = {("hi", "en", "डॉ 9001 का कमरा कहाँ है?"): ["Where is Dr 9001's room?"]}
    interp = make(table)
    r = interp.resolve("s", "डॉ. निशा वर्गीस का कमरा कहाँ है?")
    assert r.language == "hi" and r.method == "translated"
    assert r.english == "Where is Dr Nisha Varghese's room?"  # the sheet's spelling, whatever the model made of it


def test_short_replies_use_the_lexicon_and_keep_the_language(make):
    interp = make({})
    assert interp.resolve("s", "ಹೌದು").english == "yes" and interp.resolve("s", "ಹೌದು").method == "lexicon"
    r = interp.resolve("s", "ok")  # Latin, short: still the language of the conversation
    assert r.language == "kn" and r.english == "ok"
    assert interp.resolve("s", "where is room 874 please").language == "en"  # a real English question switches back


def test_buttons_send_their_english_meaning(make):
    interp = make({})
    labels = interp.localize_options("s", ["Skip", "Dr Jossy P George"], "kn")
    assert labels[0] == phrases.PHRASES["opt_skip"]["kn"] and labels[1] == "Dr Jossy P George"  # a name stays as it is
    interp.set_language("s", "kn")
    assert interp.resolve("s", labels[0]).english == "Skip"


def test_no_translator_means_a_polite_failure_not_a_crash(settings, kb):
    from voice_memory.i18n.translate import NoTranslator

    interp = Interpreter(settings.language, NoTranslator())
    r = interp.resolve("s", "ಕೊಠಡಿ 874 ಎಲ್ಲಿದೆ?")
    assert r.language == "kn" and r.english is None and r.method == "failed"


def test_every_supported_language_is_defined():
    assert set(LANGUAGES) == {"en", *SUPPORTED}
    assert all(l.bcp47 and l.nllb for l in LANGUAGES.values())


def test_a_phrase_slot_never_runs_across_sentences():
    para = ("The receptionist is on leave. You can meet Dr Cynthia T, the programme coordinator, in room 876. "
            "Dr Cynthia T is in a class until 11:45 am.")
    assert phrases.match(para) is None  # a paragraph is not one phrase
    m = phrases.match("Dr Cynthia T is in a class until 11:45 am.")
    assert m.slots == {"name": "Dr Cynthia T", "time": "11:45 am"}
    assert phrases.match("Dr Nisha Varghese's email is nisha.varghese@christuniversity.in.").slots["email"] == \
        "nisha.varghese@christuniversity.in"  # dots inside an address are fine


def test_times_are_spoken_as_times_not_digit_by_digit():
    from voice_memory.i18n.times import speak_clocks

    assert speak_clocks("सुबह 7:30", "hi") == "सुबह सात बजकर तीस मिनट"
    assert speak_clocks("ಮಧ್ಯಾಹ್ನ 1:45", "kn") == "ಮಧ್ಯಾಹ್ನ ಒಂದು ಗಂಟೆ ನಲವತ್ತೈದು ನಿಮಿಷ"
    assert speak_clocks("காலை 9:00", "ta") == "காலை ஒன்பது மணி"
    assert speak_clocks("ఉదయం 7:30", "te") == "ఉదయం ఏడు గంటల ముప్పై నిమిషాలకు"
    assert speak_clocks("രാവിലെ 10:15", "ml") == "രാവിലെ പത്ത് മണി പതിനഞ്ച് മിനിറ്റ്"
    assert speak_clocks("सुबह 7:32", "hi") == "सुबह सात बजकर तीस दो मिनट"
    assert speak_clocks("room 876", "hi") == "room 876"  # other numbers are the caller's
    for lang in ("hi", "kn", "ml", "te", "ta"):
        for h in range(1, 13):
            for m in range(0, 60):
                out = speak_clocks(f"{h}:{m:02d}", lang)
                assert not any(c.isdigit() or c == ":" for c in out), (lang, h, m, out)


# ----------------------------------------------------------------------------- speed: batching, warming, voices


class Counting:
    """A translator that records every call to the model (the texts in it), to see what was batched."""

    ready = True

    def __init__(self, table):
        self.table, self.batches = table, []

    def translate(self, texts, src, tgt):
        return [alts[0] for alts in self.translate_nbest(texts, src, tgt, 1)]

    def translate_nbest(self, texts, src, tgt, n=3):
        self.batches.append(list(texts))
        return [list(self.table.get((src, tgt, t), [t])) for t in texts]


@pytest.fixture
def counting(settings, kb):
    def build(table, **cfg):
        language = settings.language.model_copy(update=cfg)
        matcher = NameMatcher.from_kb(kb, auto_min=88, ask_min=80, margin=8, max_options=3)
        interp = Interpreter(language, Counting(table), matcher=matcher, names=[p.name for p in kb.people.values()])
        return interp, interp.translator
    return build


def test_a_multi_sentence_answer_is_translated_in_one_call(counting):
    table = {("en", "kn", "The office is on the eighth floor."): ["ಕಚೇರಿ ಎಂಟನೇ ಮಹಡಿಯಲ್ಲಿದೆ."],
             ("en", "kn", "Turn left at the lift."): ["ಲಿಫ್ಟ್ ಬಳಿ ಎಡಕ್ಕೆ ತಿರುಗಿ."],
             ("en", "kn", "Walk to the end."): ["ಕೊನೆಯವರೆಗೆ ನಡೆಯಿರಿ."]}
    interp, model = counting(table)
    said = interp.say("The office is on the eighth floor. Turn left at the lift. Walk to the end.", "kn")
    assert said.complete and "ಎಂಟನೇ" in said.text and "ಎಡಕ್ಕೆ" in said.text
    assert len(model.batches) == 1 and len(model.batches[0]) == 3  # one call to the model, not three


def test_say_many_translates_every_text_together(counting):
    table = {("en", "ta", "Turn left."): ["இடது பக்கம் திரும்புங்கள்."], ("en", "ta", "Turn right."): ["வலது பக்கம் திரும்புங்கள்."]}
    interp, model = counting(table)
    out = interp.say_many(["Turn left.", "Turn right."], "ta")
    assert [o.text for o in out] == ["இடது பக்கம் திரும்புங்கள்.", "வலது பக்கம் திரும்புங்கள்."]
    assert len(model.batches) == 1


def test_one_sentence_is_not_batched_and_a_cached_one_is_not_asked_again(counting):
    interp, model = counting({("en", "hi", "Turn left."): ["बाएँ मुड़ें।"]})
    interp.say("Turn left.", "hi")
    interp.say("Turn left.", "hi")
    assert len(model.batches) == 1 and model.batches[0] == ["Turn left."]


def test_names_are_written_in_every_script_in_one_batch_per_language(counting):
    interp, model = counting({})
    names = ["Nisha Varghese", "Deepa V Jose"]
    assert interp.book.prefill(names, ["hi", "kn"]) == 4
    assert len(model.batches) == 2 and model.batches[0] == names  # one call per language, not one per name
    assert interp.book.script("Nisha Varghese", "kn") and interp.book.prefill(names, ["hi", "kn"]) == 0  # remembered


def test_warm_up_never_raises_and_fills_the_name_book(counting):
    interp, model = counting({})
    interp.warm_up(["hi"])  # the fake echoes English back: checks fail quietly, nothing is raised
    assert interp.book.script(next(iter(interp._known_names)), "hi")


def test_automatic_voice_limit_follows_the_computer_memory():
    from voice_memory.speech.sysmem import automatic_voice_limit, memory_mb

    assert automatic_voice_limit(16_000) == 5 and automatic_voice_limit(8_192) == 3
    assert automatic_voice_limit(5_900) == 2 and automatic_voice_limit(None) == 2
    total, available = memory_mb()
    assert total is None or total > 0
    assert available is None or available >= 0


def test_voices_preload_only_while_memory_is_free(settings, monkeypatch):
    from voice_memory.speech.tts import IndicVoices

    cfg = settings.tts.indic.model_copy(update={"max_loaded": 5, "preload": ["hi", "kn", "ml"], "reserve_mb": 1000})
    voices = IndicVoices(cfg)
    loaded = []
    monkeypatch.setattr(voices, "_ensure", lambda lang: loaded.append(lang) or (None, None))
    voices._memory_mb = lambda: (16_000, 8_000)
    voices.preload(background=False)
    assert loaded == ["hi", "kn", "ml"]  # plenty of room: all of them
    loaded.clear()
    voices._memory_mb = lambda: (6_000, 500)
    voices.preload(background=False)
    assert loaded == []  # below the reserve: nothing is loaded, the first use loads it as before
    assert IndicVoices(cfg.model_copy(update={"max_loaded": 0})).limit >= 2


def test_hand_written_spellings_win_and_titles_are_composed(counting):
    interp, _ = counting({})
    assert interp.book.script("Cynthia T", "hi") == "सिंथिया टी"
    assert interp.book.script("Dr Cynthia T", "kn") == "ಡಾ. ಸಿಂಥಿಯಾ ಟಿ"


def test_a_sentence_already_spoken_is_not_synthesised_again(settings, monkeypatch):
    from voice_memory.speech.tts import IndicVoices

    voices = IndicVoices(settings.tts.indic)
    voices._spoken[("hi", "नमस्ते")] = b"RIFFcached"
    monkeypatch.setattr(voices, "_ensure", lambda lang: (_ for _ in ()).throw(AssertionError("the model was used")))
    assert voices.wav("नमस्ते", "hi") == b"RIFFcached"


def _stt_hearing(probs, hint_allowed=("en", "hi", "kn", "ml", "ta", "te")):
    """A FasterWhisperSTT with a stand-in language detector (no models are loaded)."""
    from types import SimpleNamespace

    from voice_memory.speech.stt import FasterWhisperSTT

    stt = object.__new__(FasterWhisperSTT)
    stt._allowed = list(hint_allowed)
    stt._cfg = SimpleNamespace(switch_confidence=0.55)
    stt._detect = "d"
    stt._get = lambda name: SimpleNamespace(detect_language=lambda audio, **kw: ("x", 0, list(probs.items())))
    return stt


def test_speaking_malayalam_overrules_a_screen_set_to_hindi():
    stt = _stt_hearing({"ml": 0.85, "hi": 0.05, "ta": 0.05})
    assert stt._language(None, "hi") == "ml"  # clearly Malayalam: the language on screen does not decide
    assert stt._language(None, None) == "ml" and stt._language(None, "en") == "ml"


def test_an_unsure_detection_keeps_the_language_chosen():
    stt = _stt_hearing({"ta": 0.40, "kn": 0.35, "hi": 0.1})
    assert stt._language(None, "kn") == "kn"  # Kannada is easily heard as Tamil: below the threshold, the choice stands
    assert stt._language(None, None) == "ta"  # nothing chosen: the likeliest one
