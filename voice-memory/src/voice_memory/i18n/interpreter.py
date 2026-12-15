"""Understanding visitors in Hindi, Kannada, Malayalam, Telugu and Tamil, and answering in the same language.

    visitor (Kannada) --detect--> --protect names--> --translate--> English question --> the existing pipeline
    English answer --protect names, times, numbers--> --translate, one sentence at a time--> --check--> --put back--> Kannada

What keeps it accurate, because a translation model on its own is not safe for facts:

* **Names** are the biggest risk (the model turns "Varghese" into "Vargas", or translates "Joy" as "happiness"). A name
  said in Indian script is matched to the faculty sheet *by sound* and travels through the translator as a number
  (9001), then the sheet's own spelling is put back. In answers the name goes through the same way, so the screen shows
  exactly the name on the door, and the voice reads its script form.
* **Times** are never translated: "1:45 pm" came back as "evening 1:45". They travel as numbers too and are written
  here, with the right word for the part of the day (``times.py``).
* **One sentence at a time.** The model silently drops the second sentence of a pair.
* **Every translation is checked**: all placeholders present once, every other number and e-mail kept, the sentence
  really in the target script, not cut short. The model's next-best alternatives are tried before giving up; if none
  passes, that sentence is shown in English rather than wrong.
* The fixed messages that matter most come from ``phrases.py`` (hand-written, instant, always right).
* Translations are cached; most answers have the same shape for every person, so the cache sees them once.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import unicodedata
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from rapidfuzz import fuzz

from voice_memory.config import LanguageSettings
from voice_memory.i18n import phrases
from voice_memory.i18n.languages import Detection, _script_of, ascii_digits, detect
from voice_memory.i18n.scripts import (_LETTER_SOUNDS, DIGIT_WORDS, fold_tamil, latin_to_script, spell_letters,
                                       to_latin)
from voice_memory.i18n.times import TIME_RE, render_time, speak_clocks
from voice_memory.i18n.translate import Translator, TranslatorUnavailable
from voice_memory.names import NameMatcher, _similarity, phonetic_key

log = logging.getLogger(__name__)

NAME_BASE = 9001  # a name travels through the translator as 9001, 9002 ...
TIME_BASE = 8001  # a time of day as 8001, 8002 ...
NUM_BASE = 7001  # any other number (a room, a distance, a count) as 7001, 7002 ...
EMAIL_BASE = 6001  # an e-mail address as 6001, 6002 ... (restored letter for letter)
_PLACEHOLDER = re.compile(r"(?<!\d)([6789]\d{3})(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_ORDINAL = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)\b", re.IGNORECASE)
_ORDINAL_WORDS = ["", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth",
                  "eleventh", "twelfth", "thirteenth", "fourteenth", "fifteenth", "sixteenth", "seventeenth",
                  "eighteenth", "nineteenth", "twentieth"]
_LIST_GAP = re.compile(r"^\s*(?:,\s*(?:(and|or)\s+)?|\s+(and|or)\s+)$", re.IGNORECASE)
_LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# a title and the words that join a list of people, as they are written in each language
_TITLE_WORD = {
    "hi": {"Dr": "डॉ.", "Fr": "फादर", "Prof": "प्रो."}, "kn": {"Dr": "ಡಾ.", "Fr": "ಫಾದರ್", "Prof": "ಪ್ರೊ."},
    "ml": {"Dr": "ഡോ.", "Fr": "ഫാദർ", "Prof": "പ്രൊഫ."}, "te": {"Dr": "డా.", "Fr": "ఫాదర్", "Prof": "ప్రొ."},
    "ta": {"Dr": "டாக்டர்", "Fr": "பாதர்", "Prof": "பேராசிரியர்"},
}
# Spellings written by hand for names the model and the letter-by-letter fallback get wrong. Extend after a native
# speaker has listened to the voice; a titled name ("Dr Cynthia T") is built from the title word and this spelling.
_SPELLINGS = {
    "Cynthia T": {"hi": "सिंथिया टी", "kn": "ಸಿಂಥಿಯಾ ಟಿ", "ml": "സിന്തിയ ടി", "ta": "சிந்தியா டி", "te": "సింథియా టి"},
}
_JOIN_WORD = {
    "and": {"hi": "और", "kn": "ಮತ್ತು", "ml": "കൂടാതെ", "te": "మరియు", "ta": "மற்றும்"},
    "or": {"hi": "या", "kn": "ಅಥವಾ", "ml": "അല്ലെങ്കിൽ", "te": "లేదా", "ta": "அல்லது"},
}
# words a translator renders badly for a university receptionist ("hostel" -> "accommodation"): said in English instead
_GLOSSARY: dict[str, list[tuple[str, list[str]]]] = {
    "hi": [("hostel", ["हॉस्टल", "होस्टल", "छात्रावास"]), ("fee", ["फीस", "शुल्क"]),
           ("washroom", ["शौचालय", "वॉशरूम", "टॉयलेट", "बाथरूम"]), ("lift", ["लिफ्ट"]), ("which room", ["किस कमरे", "कौन से कमरे", "कौन सा कमरा"])],
    "kn": [("hostel", ["ಹಾಸ್ಟೆಲ್", "ವಸತಿ ನಿಲಯ", "ವಸತಿನಿಲಯ"]), ("fee", ["ಶುಲ್ಕ", "ಫೀಸ್"]),
           ("washroom", ["ಶೌಚಾಲಯ", "ವಾಶ್\u200cರೂಮ್", "ವಾಶ್ರೂಮ್", "ಟಾಯ್ಲೆಟ್"]), ("lift", ["ಲಿಫ್ಟ್"]), ("which room", ["ಯಾವ ಕೊಠಡಿ"])],
    "ml": [("hostel", ["ഹോസ്റ്റൽ", "ഹോസ്റ്റല്"]), ("fee", ["ഫീസ്", "ഫീസ", "ഫീ"]),
           ("washroom", ["ശുചിമുറി", "ടോയ്\u200cലറ്റ്", "ടോയ്ലറ്റ്", "വാഷ്\u200cറൂം"]), ("lift", ["ലിഫ്റ്റ്"]), ("which room", ["ഏത് മുറി", "ഏത് റൂം"])],
    "te": [("hostel", ["హాస్టల్", "వసతి గృహ"]), ("fee", ["ఫీజు", "ఫీజ", "రుసుము"]),
           ("washroom", ["టాయిలెట్", "వాష్\u200cరూమ్", "మరుగుదొడ్డి"]), ("lift", ["లిఫ్ట్"]), ("which room", ["ఏ గది"])],
    "ta": [("hostel", ["விடுதி", "ஹாஸ்டல்"]), ("fee", ["கட்டண"]), ("washroom", ["கழிப்பறை", "கழிவறை", "டாய்லெட்"]),
           ("lift", ["லிஃப்ட்", "லிப்ட்"]), ("which room", ["எந்த அறை"])],
}
_GLOSSARY_RE = {
    lang: [(re.compile(r"(?<![\u0900-\u0DFF])(?:" + "|".join(re.escape(t).replace(r"\ ", r"\s*") for t in terms) +
                       r")[\u0900-\u0DFF]*"), english) for english, terms in entries]
    for lang, entries in _GLOSSARY.items()
}
_NUMBER = re.compile(r"(?<![\w@.,/:-])\d[\d,]*\d(?![\w@])|(?<![\w@.,/:-])\d(?![\w@])")

# ---- what a visitor says as a whole utterance, in each language: yes, no, skip ... (the model is unreliable on one word)
_SHORT: dict[str, dict[str, list[str]]] = {
    "yes": {
        "hi": ["हाँ", "हां", "जी हाँ", "जी हां", "जी", "ठीक है", "हाँ भेज दें", "हाँ, भेज दें", "भेज दो", "भेज दें"],
        "kn": ["ಹೌದು", "ಸರಿ", "ಹೌದು, ಕಳುಹಿಸಿ", "ಹೌದು ಕಳುಹಿಸಿ", "ಓಕೆ", "ಹೂಂ"],
        "ml": ["അതെ", "ശരി", "അതെ, അയയ്ക്കുക", "ഓക്കെ", "ആം"],
        "te": ["అవును", "సరే", "అవును, పంపండి", "ఓకే", "ఔను"],
        "ta": ["ஆம்", "ஆமாம்", "சரி", "ஆம், அனுப்புங்கள்", "ஓகே"],
    },
    "no": {
        "hi": ["नहीं", "ना", "नहीं धन्यवाद", "नहीं, रद्द करें"],
        "kn": ["ಇಲ್ಲ", "ಬೇಡ", "ಇಲ್ಲ, ರದ್ದುಮಾಡಿ"],
        "ml": ["ഇല്ല", "വേണ്ട", "വേണ്ട, റദ്ദാക്കുക"],
        "te": ["లేదు", "వద్దు", "వద్దు, రద్దు చేయండి"],
        "ta": ["இல்லை", "வேண்டாம்", "இல்லை, ரத்து செய்யுங்கள்"],
    },
    "skip": {
        "hi": ["छोड़ें", "छोड़ दें", "छोड़ दो", "स्किप"],
        "kn": ["ಬಿಟ್ಟುಬಿಡಿ", "ಸ್ಕಿಪ್", "ಬೇಡ ಬಿಡಿ"],
        "ml": ["ഒഴിവാക്കുക", "സ്കിപ്പ്", "വേണ്ട"],
        "te": ["దాటవేయండి", "స్కిప్"],
        "ta": ["தவிர்க்கவும்", "தவிர்", "ஸ்கிப்"],
    },
    "cancel": {
        "hi": ["रद्द करें", "रद्द करो", "कैंसल", "रुकिए", "रुको"],
        "kn": ["ರದ್ದುಮಾಡಿ", "ಕ್ಯಾನ್ಸಲ್", "ನಿಲ್ಲಿಸಿ"],
        "ml": ["റദ്ദാക്കുക", "ക്യാൻസൽ", "നിർത്തുക"],
        "te": ["రద్దు చేయండి", "క్యాన్సల్", "ఆపండి"],
        "ta": ["ரத்து செய்யுங்கள்", "ரத்து செய்", "கேன்சல்", "நிறுத்துங்கள்"],
    },
    "thank you": {
        "hi": ["धन्यवाद", "शुक्रिया", "बहुत धन्यवाद"],
        "kn": ["ಧನ್ಯವಾದಗಳು", "ಧನ್ಯವಾದ"],
        "ml": ["നന്ദി"],
        "te": ["ధన్యవాదాలు"],
        "ta": ["நன்றி"],
    },
    "hello": {
        "hi": ["नमस्ते", "हैलो", "हेलो", "नमस्कार"],
        "kn": ["ನಮಸ್ಕಾರ", "ಹಲೋ"],
        "ml": ["നമസ്കാരം", "ഹലോ"],
        "te": ["నమస్కారం", "హలో"],
        "ta": ["வணக்கம்", "ஹலோ"],
    },
    "the first one": {
        "hi": ["पहला", "पहला वाला", "पहले वाला"], "kn": ["ಮೊದಲನೆಯದು", "ಮೊದಲನೆಯದ್ದು", "ಮೊದಲ"],
        "ml": ["ആദ്യത്തേത്", "ഒന്നാമത്തേത്"], "te": ["మొదటిది", "మొదటి"], "ta": ["முதலாவது", "முதல்"],
    },
    "the second one": {
        "hi": ["दूसरा", "दूसरा वाला"], "kn": ["ಎರಡನೆಯದು", "ಎರಡನೆಯದ್ದು"],
        "ml": ["രണ്ടാമത്തേത്"], "te": ["రెండవది", "రెండోది"], "ta": ["இரண்டாவது"],
    },
}
_SHORT_LOOKUP: dict[tuple[str, str], str] = {
    (lang, _n): english
    for english, by_lang in _SHORT.items() for lang, items in by_lang.items()
    for _n in [re.sub(r"[\s.,!?।]+", " ", i).strip().casefold() for i in items]
}

# titles before a name and honorifics after it, in each script (for deciding a name-like word is a name)
_TITLES = {
    "hi": ["डॉ", "डॉक्टर", "प्रो", "प्रोफेसर", "फादर", "श्री", "श्रीमती", "डा"],
    "kn": ["ಡಾ", "ಡಾಕ್ಟರ್", "ಪ್ರೊ", "ಪ್ರೊಫೆಸರ್", "ಫಾದರ್", "ಶ್ರೀ", "ಶ್ರೀಮತಿ"],
    "ml": ["ഡോ", "ഡോക്ടർ", "പ്രൊഫ", "പ്രൊഫസർ", "ഫാദർ", "ശ്രീ", "ശ്രീമതി"],
    "te": ["డా", "డాక్టర్", "ప్రొఫెసర్", "ఫాదర్", "శ్రీ", "శ్రీమతి"],
    "ta": ["டாக்டர்", "டாக்", "பேராசிரியர்", "பாதர்", "திரு", "திருமதி", "டா"],
}
_HONORIFICS = {
    "hi": ["मैम", "मैडम", "सर", "जी"], "kn": ["ಮೇಡಂ", "ಮೇಮ್", "ಸರ್", "ಅವರು", "ಅವರ"],
    "ml": ["മാഡം", "മാം", "സർ"], "te": ["మేడం", "మేడమ్", "సర్", "గారు", "గారి"], "ta": ["மேடம்", "சார்", "அவர்கள்"],
}
# question words that sound a little like a name but never are
_NOT_NAMES = {
    "hi": ["कौन", "कहाँ", "कहां", "क्या", "कब", "कैसे", "कितना", "समय", "आज", "कल", "हैं", "में"],
    "kn": ["ಯಾರು", "ಎಲ್ಲಿ", "ಏನು", "ಯಾವಾಗ", "ಹೇಗೆ", "ಸಮಯ", "ಇಂದು", "ನಾಳೆ"],
    "ml": ["ആരാണ്", "എവിടെ", "എന്ത്", "എപ്പോൾ", "എങ്ങനെ", "സമയം", "ഇന്ന്", "നാളെ"],
    "te": ["ఎవరు", "ఎక్కడ", "ఏమి", "ఎప్పుడు", "ఎలా", "సమయం", "ఈరోజు", "రేపు"],
    "ta": ["யார்", "எங்கே", "என்ன", "எப்போது", "எப்படி", "நேரம்", "இன்று", "நாளை"],
}

_TITLE_DOT = {lang: re.compile(r"(?<![\u0900-\u0DFF])(" + "|".join(map(re.escape, titles)) + r")\.")
              for lang, titles in _TITLES.items()}

# the translator's choice of word for a place, put back to the word the knowledge base uses
_DOMAIN_FIXES = [
    (re.compile(r"\b(toilets?|bathrooms?|restrooms?|lavator(?:y|ies)|wc)\b", re.I), "washroom"),
    (re.compile(r"\b(elevators?)\b", re.I), "lift"),
    (re.compile(r"\bDr\.\s*"), "Dr "),
]
_TRAILING_PUNCT = re.compile(r"\s+([?.!,;:])")
_SENTENCE_END = re.compile(
    r"(?<=[.!?।])\s+(?=\S)(?<!\bDr\.\s)(?<!\bFr\.\s)(?<!\bProf\.\s)")  # "Dr. Nisha" is not a sentence end


def _tokens(text: str) -> list[tuple[int, int, str]]:
    """Words of an Indian-script text: runs of letters and combining marks (a plain \\w would cut them at vowel signs)."""
    out, start = [], None
    for i, ch in enumerate(text):
        cat = unicodedata.category(ch)
        word = cat[0] in "LM" or ch in "‌‍"
        if word and start is None:
            start = i
        elif not word and start is not None:
            out.append((start, i, text[start:i]))
            start = None
    if start is not None:
        out.append((start, len(text), text[start:]))
    return out


@dataclass
class Resolved:
    """What the visitor said, in English, and in which language."""

    language: str
    english: str | None  # None: it could not be translated
    original: str
    detection: Detection
    method: str  # passthrough | lexicon | option | translated | failed | unsupported
    names: dict[str, str] = field(default_factory=dict)


@dataclass
class Said:
    """An answer in the visitor's language: ``text`` for the screen, ``speech`` for the voice."""

    text: str
    speech: str
    complete: bool = True  # False: at least one sentence is left in English (it could not be translated safely)
    method: str = "translated"  # phrase | translated | cached | english


class _LRU(OrderedDict):
    def __init__(self, size: int):
        super().__init__()
        self._size = max(16, size)

    def get_(self, key):
        if key in self:
            self.move_to_end(key)
            return self[key]
        return None

    def put(self, key, value):
        self[key] = value
        self.move_to_end(key)
        while len(self) > self._size:
            self.popitem(last=False)


class _Store:
    """Translations kept on disk (one JSON line each), so a restart does not forget them."""

    def __init__(self, path: Path, cache: _LRU):
        self._path, self._lock = path, threading.Lock()
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    cache.put(tuple(row["k"]), row["v"])
                except (ValueError, KeyError, TypeError):
                    continue
        except OSError:
            pass

    def add(self, key: tuple, value: str) -> None:
        try:
            with self._lock:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                with self._path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps({"k": list(key), "v": value}, ensure_ascii=False) + "\n")
        except OSError:
            pass


class NameBook:
    """How a person's name is written in each script, for the voice. Remembered in a JSON file between runs."""

    def __init__(self, path: Path, translator: Translator | None):
        self._path = path
        self._translator = translator
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, str]] = {}
        try:
            self._data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

    def script(self, name: str, lang: str) -> str:
        """``name`` ("Nisha Varghese") written in ``lang``'s script."""
        key = name.strip()
        fixed = self._written(key, lang)
        if fixed:
            return fixed
        with self._lock:
            hit = self._data.get(lang, {}).get(key)
        if hit:
            return hit
        rendered = self._ask_translator(key, lang) or latin_to_script(key, lang)
        with self._lock:
            self._data.setdefault(lang, {})[key] = rendered
            self._save()
        return rendered

    @staticmethod
    def _written(name: str, lang: str) -> str | None:
        """A spelling written by hand, for the name or for the name behind a title."""
        if name in _SPELLINGS:
            return _SPELLINGS[name].get(lang)
        title, _, rest = name.partition(" ")
        if title in _TITLE_WORD.get(lang, {}) and rest in _SPELLINGS and _SPELLINGS[rest].get(lang):
            return f"{_TITLE_WORD[lang][title]} {_SPELLINGS[rest][lang]}"
        return None

    def _ask_translator(self, name: str, lang: str) -> str | None:
        """The model writes names well (it has seen them transliterated); keep its spelling only when, read back, it
        still sounds like the name: a model that *translates* a name ("Joy" -> "happiness") fails this."""
        if self._translator is None or not self._translator.ready:
            return None
        try:
            out = self._translator.translate([name], "en", lang)[0]
        except Exception:  # noqa: BLE001
            return None
        return self._accept(name, out, lang)

    @staticmethod
    def _accept(name: str, out: str, lang: str) -> str | None:
        want = phonetic_key(re.sub(r"[^a-z]", "", name.casefold()))
        got = phonetic_key(to_latin(out, lang))
        if lang == "ta":
            want, got = fold_tamil(want), fold_tamil(got)
        return out if want and fuzz.ratio(want, got) >= 68 else None

    def prefill(self, names: Iterable[str], languages: Iterable[str]) -> int:
        """Write every name in every language now, one batch per language, instead of one slow translation per name the
        first time a visitor meets it. Returns how many spellings were added."""
        if self._translator is None or not self._translator.ready:
            return 0
        added = 0
        for lang in languages:
            with self._lock:
                todo = [n for n in dict.fromkeys(x.strip() for x in names if x.strip()) if not self._data.get(lang, {}).get(n)]
            if not todo:
                continue
            try:
                outs = self._translator.translate(todo, "en", lang)
            except Exception:  # noqa: BLE001 - each name is then done on demand, as before
                continue
            with self._lock:
                for name, out in zip(todo, outs):
                    self._data.setdefault(lang, {})[name] = self._accept(name, out, lang) or latin_to_script(name, lang)
                    added += 1
                self._save()
        return added

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._data, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        except OSError:
            pass


class Interpreter:
    def __init__(self, cfg: LanguageSettings, translator: Translator, matcher: NameMatcher | None = None,
                 names: Iterable[str] = (), extra_names: Callable[[], Iterable[str]] | None = None):
        self.cfg = cfg
        self.translator = translator
        self._matcher = matcher
        self._known_names = sorted({n for n in names}, key=len, reverse=True)  # full names without titles, longest first
        self._extra_names = extra_names
        self._cache = _LRU(cfg.cache_size)
        self._alts = _LRU(512)  # (src, tgt, text) -> the model's alternatives, fetched together ahead of use
        self._disk = _Store(cfg.translations_cache, self._cache)
        self._letters: dict[str, dict[str, str]] = {}
        self._patterns: list[re.Pattern[str]] = []
        self._patterns_for: tuple[str, ...] | None = None
        self._session_lang: dict[str, tuple[str, int]] = {}
        self._options: dict[str, dict[str, str]] = {}
        self._lock = threading.Lock()
        self.book = NameBook(cfg.names_cache, translator)

    # ----------------------------------------------------------------------- state

    @property
    def enabled(self) -> bool:
        return self.cfg.enabled

    @property
    def translator_ready(self) -> bool:
        return self.translator.ready

    def forget(self, session_id: str) -> None:
        with self._lock:
            self._session_lang.pop(session_id, None)
            self._options.pop(session_id, None)

    def session_language(self, session_id: str) -> str:
        return self._session_lang.get(session_id, ("en", 0))[0]

    def set_language(self, session_id: str, code: str) -> None:
        if code in self.cfg.supported:
            with self._lock:
                self._session_lang[session_id] = (code, 0)

    # ----------------------------------------------------------------------- the visitor's words

    def resolve(self, session_id: str, text: str, hint: str | None = None) -> Resolved:
        """Detect the language and make an English question of it."""
        det = detect(text, min_share=self.cfg.min_script_share, romanized=self.cfg.romanized)
        if det.method == "unsupported":
            return Resolved("en", None, text, det, "unsupported")
        sticky = self.session_language(session_id)
        lang = det.language if det.language in self.cfg.supported else "en"
        short = len(re.findall(r"\w+", text)) <= self.cfg.sticky_max_words
        if det.method in ("latin", "empty") and hint in self.cfg.supported and hint != "en" and short:
            lang = hint  # speech-to-text said it heard this language and wrote Latin letters: trust it for a short reply
        elif det.method in ("latin", "empty") and sticky != "en" and short:
            lang = sticky  # "yes", "3", "ok" keep the language of the conversation
        with self._lock:
            self._session_lang[session_id] = (lang, 0)
        if lang == "en" or det.method in ("latin", "romanized", "empty"):
            # English, or Hindi/... typed in English letters: the English pipeline copes with those words as they are
            return Resolved(lang, ascii_digits(text).strip(), text, det, "passthrough")
        mapped = self._options.get(session_id, {}).get(text.strip())
        if mapped is not None:
            return Resolved(lang, mapped, text, det, "option")
        return self._to_english(text, lang, det)

    def _to_english(self, text: str, lang: str, det: Detection) -> Resolved:
        t = ascii_digits(text).strip()
        short = _SHORT_LOOKUP.get((lang, re.sub(r"[\s.,!?।]+", " ", t).strip().casefold()))
        if short:
            return Resolved(lang, short, text, det, "lexicon")
        t = _TITLE_DOT[lang].sub(r"\1", t) if lang in _TITLE_DOT else t  # "ഡോ." is a title, not the end of a sentence
        for pattern, term in _GLOSSARY_RE.get(lang, []):
            t = pattern.sub(f" {term} ", t)
        t = re.sub(r"\s+", " ", t).strip()
        try:
            protected, names = self._protect_names(t, lang)
            english = self._inbound(protected, lang)
            if not all(re.search(rf"(?<!\d){p}(?!\d)", english) for p in names):
                # the translator dropped a name: translate again leaving the names to it (and to the English matcher)
                names = {}
                english = self._inbound(t, lang)
        except TranslatorUnavailable:
            return Resolved(lang, None, text, det, "failed")
        except Exception as exc:  # noqa: BLE001 - a translation problem must never crash a turn
            log.error("translation failed: %s", exc)
            return Resolved(lang, None, text, det, "failed")
        for placeholder, name in names.items():
            english = re.sub(rf"(?<!\d){placeholder}(?!\d)", name, english)
        for pattern, repl in _DOMAIN_FIXES:
            english = pattern.sub(repl, english)
        english = _TRAILING_PUNCT.sub(r"\1", re.sub(r"\s+", " ", english)).strip()
        if _PLACEHOLDER.search(english):  # a placeholder the translator invented or left behind
            english = _PLACEHOLDER.sub("", english)
        return Resolved(lang, english, text, det, "translated", names)

    def _inbound(self, text: str, lang: str) -> str:
        parts = [p for p in re.split(r"(?<=[?.!।])\s+", text) if p.strip()] or [text]
        return " ".join(self._translate_checked(p, lang, "en", must_keep=set(_PLACEHOLDER.findall(p))) for p in parts)

    def _protect_names(self, text: str, lang: str) -> tuple[str, dict[str, str]]:
        """Replace names said in Indian script by numbers, remembering the sheet's spelling of each."""
        if self._matcher is None or lang not in _TITLES:
            return text, {}
        titles = {t.casefold() for t in _TITLES[lang]}
        honorifics = {h.casefold() for h in _HONORIFICS.get(lang, [])}
        blocked = {w.casefold() for w in _NOT_NAMES.get(lang, [])}
        toks = _tokens(text)
        words = sorted(self._matcher.words)
        letters = self._letter_sounds(lang)
        cands: dict[int, tuple[str, float, bool]] = {}  # token index -> (name word, score, sure on its own)
        for i, (s_, e_, tok) in enumerate(toks):
            low = tok.casefold()
            if low in titles or low in honorifics or low in blocked:
                continue
            latin = to_latin(tok, lang)
            if latin in letters:  # an initial: "வி" is V
                cands[i] = (letters[latin], 100.0, False)
                continue
            if len(latin) < 3:
                continue
            titled = i > 0 and toks[i - 1][2].rstrip(".").casefold() in titles
            honored = i + 1 < len(toks) and toks[i + 1][2].casefold() in honorifics
            best = self._best_word(latin, words, lang)
            if best is not None:
                cands[i] = (best[0], best[1], best[1] >= 92 or (best[1] >= 80 and (titled or honored)))
        accepted = {i for i, (w, sc, sure) in cands.items() if sure and len(w) > 1}
        changed = True
        while changed:  # a word next to a name joins it at a lower bar ("Binayak" is sure, "Dutta" is only close)
            changed = False
            for i, (w, sc, sure) in cands.items():
                near = i - 1 in accepted or i + 1 in accepted
                close = abs(len(to_latin(toks[i][2], lang)) - len(w)) <= 2  # "Dutta" for "datta", not a long other word
                if i not in accepted and near and ((len(w) == 1) or (sc >= 84 and close)):
                    accepted.add(i)
                    changed = True
        groups: list[list[int]] = []
        for i in sorted(accepted):
            if groups and i == groups[-1][-1] + 1:
                groups[-1].append(i)
            else:
                groups.append([i])
        groups = [g for g in groups if any(len(cands[i][0]) > 1 for i in g)]  # initials alone are not a name
        mapping: dict[str, str] = {}
        out = text
        for n, group in reversed(list(enumerate(groups))):
            placeholder = str(NAME_BASE + n)
            mapping[placeholder] = " ".join(cands[i][0].capitalize() for i in group)
            out = out[: toks[group[0]][0]] + placeholder + out[toks[group[-1]][1]:]
        return out, mapping

    def _letter_sounds(self, lang: str) -> dict[str, str]:
        """How each English letter name sounds in this script, as Latin letters: {"vi": "V", "ar": "R", ...}."""
        if lang not in self._letters:
            self._letters[lang] = {to_latin(latin_to_script(_LETTER_SOUNDS[L], lang, _initials=False), lang): L
                                   for L in _LETTERS}
        return self._letters[lang]

    def _best_word(self, latin: str, words: list[str], lang: str) -> tuple[str, float] | None:
        stems = [latin] + ([latin[:-k] for k in (1, 2, 3, 4) if len(latin) - k >= 5] if len(latin) >= 8 else [])
        best: tuple[str, float] | None = None
        for stem in stems:
            for w in words:
                a, b = (fold_tamil(stem), fold_tamil(w)) if lang == "ta" else (stem, w)
                score = _similarity(a, b)
                if best is None or score > best[1]:
                    best = (w, score)
        return best

    # ----------------------------------------------------------------------- translating, checked

    def _translate_checked(self, text: str, src: str, tgt: str, must_keep: set[str] | None = None) -> str:
        """One sentence, translated; the first of the model's alternatives that passes ``_ok``. When none passes,
        the best-ranked one is returned for an inbound question (a question never harms), or ``None`` for an answer."""
        must_keep = must_keep or set()
        key = (src, tgt, text)
        if (hit := self._cache.get_(key)) is not None:
            return hit
        alternatives = self._alternatives(text, src, tgt)
        for alt in alternatives:
            if self._ok(text, alt, tgt, must_keep):
                self._cache.put(key, alt)
                if tgt != "en":  # answers repeat all day and are worth keeping; what a visitor said is not written to disk
                    self._disk.add(key, alt)
                return alt
        if tgt == "en":
            return alternatives[0] if alternatives else text
        raise _Unsafe(text)

    def _alternatives(self, text: str, src: str, tgt: str) -> list[str]:
        if (ahead := self._alts.get_((src, tgt, text))) is not None:
            return ahead
        nbest = getattr(self.translator, "translate_nbest", None)
        if nbest is not None:
            return [a for a in nbest([text], src, tgt, max(1, self.cfg.translator.nbest))[0] if a.strip()]
        return [o for o in self.translator.translate([text], src, tgt) if o.strip()]

    def _prefetch(self, texts: list[str], src: str, tgt: str) -> None:
        """Translate several sentences in ONE call to the model. A batch is much faster than the same sentences one after
        another (the model works on them side by side); the results wait in ``_alts`` for ``_translate_checked``."""
        todo = [t for t in dict.fromkeys(texts)
                if self._cache.get_((src, tgt, t)) is None and self._alts.get_((src, tgt, t)) is None]
        nbest = getattr(self.translator, "translate_nbest", None)
        if len(todo) < 2 or nbest is None:
            return  # one sentence: nothing to gain
        try:
            results = nbest(todo, src, tgt, max(1, self.cfg.translator.nbest))
        except Exception:  # noqa: BLE001 - each sentence is then translated on its own, and reports its own failure
            return
        for text, alts in zip(todo, results):
            self._alts.put((src, tgt, text), [a for a in alts if a.strip()])

    def _ok(self, source: str, out: str, tgt: str, must_keep: set[str]) -> bool:
        """The checks that stand between a translation and a visitor."""
        if not out.strip():
            return False
        out_digits = ascii_digits(out)
        if not self.cfg.verify:
            return True
        found = _PLACEHOLDER.findall(out_digits)
        if sorted(found) != sorted(must_keep):  # every placeholder once, none invented
            return False
        have = re.findall(r"\d+", out_digits)
        for number in re.findall(r"\d+", source):
            if number in must_keep:
                continue
            if number not in have:  # a room number, a count ...
                return False
            have.remove(number)
        for email in re.findall(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", source):
            if email.casefold() not in out.casefold().replace(" ", ""):
                return False
        if tgt != "en" and len(source) > 25 and len(out) < 0.3 * len(source):
            return False  # cut short
        if tgt != "en" and self._script_share(out, tgt) < 0.4 and len(re.findall(r"[^\W\d_]", out)) > 6:
            return False  # not really in the language
        return True

    @staticmethod
    def _script_share(text: str, lang: str) -> float:
        letters = [c for c in text if unicodedata.category(c)[0] in "LM"]
        if not letters:
            return 1.0
        return sum(1 for c in letters if ((_script_of(c) or (None,))[0]) == lang) / len(letters)

    # ----------------------------------------------------------------------- the answer

    def say(self, english: str, lang: str) -> Said:
        """``english`` in ``lang`` (text for the screen, speech for the voice). English is returned unchanged."""
        english = english.strip()
        if lang == "en" or not english:
            return Said(english, english, True, "english")
        if (m := phrases.match(english)) is not None:
            return self._phrase(m, lang)
        key = ("say", lang, english)
        if (hit := self._cache.get_(key)) is not None:
            return hit
        sentences = [s.strip() for s in _SENTENCE_END.split(english) if s.strip()] or [english]
        prepared = {s: self._abstract(s) for s in sentences if re.search(r"[A-Za-z]", s) and phrases.match(s) is None}
        self._prefetch([a[0] for a in prepared.values()], "en", lang)  # the whole answer in one go
        screen, speech, complete = [], [], True
        for sentence in sentences:
            s = self._say_sentence(sentence, lang, prepared.get(sentence))
            screen.append(s[0])
            speech.append(s[1])
            complete &= s[2]
        said = Said(" ".join(screen), " ".join(speech), complete, "translated")
        if complete:
            self._cache.put(key, said)
        return said

    def say_many(self, texts: list[str], lang: str) -> list[Said]:
        """Several English texts (a route's steps, the notices under an answer) in ``lang``, translated together."""
        if lang != "en":
            skeletons = []
            for text in texts:
                text = text.strip()
                if not text or phrases.match(text) is not None or self._cache.get_(("say", lang, text)) is not None:
                    continue
                for sentence in (x.strip() for x in _SENTENCE_END.split(text) if x.strip()):
                    if re.search(r"[A-Za-z]", sentence) and phrases.match(sentence) is None:
                        skeletons.append(self._abstract(sentence)[0])
            self._prefetch(skeletons, "en", lang)
        return [self.say(t, lang) for t in texts]

    def warm_up(self, languages: Iterable[str] | None = None) -> None:
        """Do the slow first-time work now, in the background, instead of during a visitor's first question: load the
        translator, write every faculty name in every script, and run one sentence through each language both ways."""
        langs = [x for x in (languages or self.cfg.supported) if x != "en"]
        try:
            if hasattr(self.translator, "warm_up") and not self.translator.ready:
                self.translator.warm_up(background=False)
            if not self.translator.ready:
                return
            self.book.prefill(self._known_names, langs)
            for lang in langs:
                self.say("The office is on the eighth floor. You can meet the coordinator there.", lang)
                self._translate_checked(phrases.PHRASES["greet_1"][lang], lang, "en")
            log.info("languages warmed up: %s", ", ".join(langs))
        except Exception as exc:  # noqa: BLE001 - warming up is an optimisation: never a reason to fail
            log.warning("warm-up stopped: %s", exc)

    def _phrase(self, m: phrases.Matched, lang: str) -> Said:
        """A hand-written phrase with its slots filled: a name keeps its Latin spelling on the screen (the title in the
        language) and is read in script by the voice."""
        shown, said = {}, {}
        for k, v in m.slots.items():
            if k == "name":
                title, name = re.match(r"^(?:(Dr|Fr|Prof)\.?\s+)?(.*)$", v.strip()).groups()
                word = _TITLE_WORD.get(lang, {}).get(title or "", "")
                shown[k] = f"{word} {name}".strip()
                said[k] = f"{word} {self.book.script(name, lang)}".strip()
            elif k == "time" and (tm := TIME_RE.fullmatch(v.strip())):  # "11:45 am" -> the right word for the part of the day
                shown[k] = said[k] = render_time(int(tm.group(1)), int(tm.group(2) or 0), tm.group(3), lang)
            else:
                shown[k] = said[k] = v
        return Said(phrases.render(m.key, lang, **shown), self.spoken(phrases.render(m.key, lang, **said), lang), True,
                    "phrase")

    def _say_sentence(self, sentence: str, lang: str, abstracted=None) -> tuple[str, str, bool]:
        if not re.search(r"[A-Za-z]", sentence):
            return sentence, sentence, True
        if (m := phrases.match(sentence)) is not None:
            p = self._phrase(m, lang)
            return p.text, p.speech, True
        skeleton, names, times, numbers, emails = abstracted or self._abstract(sentence)
        try:
            translated = self._translate_checked(skeleton, "en", lang, must_keep=set(_PLACEHOLDER.findall(skeleton)))
        except (_Unsafe, TranslatorUnavailable):
            return sentence, sentence, False
        screen = speech = ascii_digits(translated)
        for ph, ref in names.items():
            screen = self._put_back(screen, ph, self._name_text(ref, lang, spoken=False), glue=not ref.is_list)
            speech = self._put_back(speech, ph, self._name_text(ref, lang, spoken=True), glue=False)
        for ph, (h, mi, mer) in times.items():
            when = render_time(h, mi, mer, lang)
            screen = re.sub(rf"(?<!\d){ph}(?!\d)", when, screen)
            speech = re.sub(rf"(?<!\d){ph}(?!\d)", when, speech)
        for table in (numbers, emails):
            for ph, text in table.items():
                screen = re.sub(rf"(?<!\d){ph}(?!\d)", lambda _m, t=text: t, screen)
                speech = re.sub(rf"(?<!\d){ph}(?!\d)", lambda _m, t=text: t, speech)
        return screen.strip(), self.spoken(speech, lang), True

    def _name_text(self, ref: "_NameRef", lang: str, *, spoken: bool) -> str:
        """The name (or the list of names) as it is put back: Latin for the screen, script for the voice."""
        shown = []
        for title, name in ref.items:
            word = _TITLE_WORD.get(lang, {}).get(title, "") if ref.is_list else ""
            shown.append(f"{word} {self.book.script(name, lang) if spoken else name}".strip())
        if not ref.is_list:
            return shown[0]
        if len(shown) == 1:
            return shown[0]
        join = _JOIN_WORD[ref.joiner or "and"][lang]
        return ", ".join(shown[:-1]) + f" {join} " + shown[-1]

    @staticmethod
    def _put_back(text: str, placeholder: str, name: str, glue: bool = True) -> str:
        # a case ending written straight onto the number ("9001ஐ") needs a hyphen once it is a Latin name
        def fix(m: re.Match[str]) -> str:
            nxt = text[m.end(): m.end() + 1]
            hyphen = "-" if glue and nxt and unicodedata.category(nxt)[0] in "LM" and not nxt.isascii() and name.isascii() else ""
            return name + hyphen

        return re.sub(rf"(?<!\d){placeholder}(?!\d)", fix, text)

    def _abstract(self, sentence: str):
        """The sentence with each e-mail, time, name and other number replaced by a placeholder number, and what each
        stood for: (skeleton, {placeholder: _NameRef}, {placeholder: (hour, minute, a|p)}, {placeholder: number},
        {placeholder: e-mail}). A run of names ("Dr A, Dr B and Dr C") becomes ONE placeholder: a translator drops names
        from lists, and the list is written in the language afterwards."""
        sentence = _ORDINAL.sub(lambda m: _ORDINAL_WORDS[int(m.group(1))] if 0 < int(m.group(1)) < len(_ORDINAL_WORDS)
                                else m.group(0), sentence)  # "8th floor" -> "eighth floor": a number the model rewrites
        in_text = set(re.findall(r"\d+", sentence))  # never hand out a number the sentence already has
        issued: set[str] = set()
        cursor = {EMAIL_BASE: EMAIL_BASE, NAME_BASE: NAME_BASE, TIME_BASE: TIME_BASE, NUM_BASE: NUM_BASE}

        def placeholder(base: int) -> str:
            n = cursor[base]
            while str(n) in in_text or str(n) in issued:
                n += 1
            cursor[base] = n + 1
            issued.add(str(n))
            return str(n)

        emails: dict[str, str] = {}

        def take_email(m: re.Match[str]) -> str:
            ph = placeholder(EMAIL_BASE)
            emails[ph] = m.group(0)
            return ph

        out = _EMAIL.sub(take_email, sentence)
        times: dict[str, tuple[int, int, str]] = {}

        def take_time(m: re.Match[str]) -> str:
            ph = placeholder(TIME_BASE)
            times[ph] = (int(m.group(1)), int(m.group(2) or 0), m.group(3))
            return ph

        out = TIME_RE.sub(take_time, out)  # before the numbers: "1:45 pm" holds numbers that are not numbers

        spans: list[tuple[int, int, int, str, str]] = []  # (start incl. title, end, name start, title, name)
        for pattern in self._name_patterns():
            for m in pattern.finditer(out):
                title = (m.group("title") or "").strip().rstrip(".")
                spans.append((m.start("title") if m.group("title") else m.start("name"), m.end("name"), m.start("name"),
                              title, m.group("name").strip()))
        spans.sort()
        chosen: list[tuple[int, int, int, str, str]] = []
        for sp in spans:
            if not chosen or sp[0] >= chosen[-1][1]:
                chosen.append(sp)
        groups: list[list[tuple[int, int, int, str, str]]] = []
        joiners: list[str | None] = []
        for sp in chosen:
            gap = _LIST_GAP.match(out[groups[-1][-1][1]: sp[0]]) if groups else None
            if gap:
                groups[-1].append(sp)
                joiners[-1] = (gap.group(1) or gap.group(2) or joiners[-1] or "and").lower()
            else:
                groups.append([sp])
                joiners.append(None)
        names: dict[str, _NameRef] = {}
        for group, joiner in reversed(list(zip(groups, joiners))):
            ph = placeholder(NAME_BASE)
            if len(group) == 1:
                _, end, name_start, title, name = group[0]
                names[ph] = _NameRef([(title, name)], None, False)
                out = out[:name_start] + ph + out[end:]  # a single person: their title stays, the model translates it
            else:
                names[ph] = _NameRef([(g[3], g[4]) for g in group], joiner, True)
                out = out[: group[0][0]] + ph + out[group[-1][1]:]
        names = dict(reversed(list(names.items())))

        numbers: dict[str, str] = {}

        def take_number(m: re.Match[str]) -> str:
            if m.group(0) in issued:
                return m.group(0)
            ph = placeholder(NUM_BASE)
            numbers[ph] = m.group(0)
            return ph

        return _NUMBER.sub(take_number, out), names, times, numbers, emails

    def _name_patterns(self) -> list[re.Pattern[str]]:
        known = [*self._known_names, *(n for n in (self._extra_names() if self._extra_names else []) if n)]
        known = sorted({re.sub(r"^(?:Dr|Fr|Prof)\.?\s+", "", n.strip()) for n in known}, key=len, reverse=True)
        if self._patterns_for == tuple(known):
            return self._patterns
        patterns = []
        title = r"(?P<title>(?:Dr|Fr|Prof)\.?\s+)"
        if known:
            alt = "|".join(re.escape(n) for n in known if n)
            patterns.append(re.compile(rf"(?<![\w]){title}?(?P<name>{alt})(?![\w])"))
        # any other "Dr Firstname Lastname" (a coordinator added since the sheet was loaded)
        patterns.append(re.compile(
            rf"\b{title}(?P<name>[A-Z][\w-]*(?:\s+(?:[A-Z][\w-]*|[A-Z]\.)){{0,3}})(?=['’]s\b|[\s,.;:!?)]|$)"))
        self._patterns, self._patterns_for = patterns, tuple(known)
        return patterns

    # ----------------------------------------------------------------------- what the voice reads

    def spoken(self, text: str, lang: str) -> str:
        """Text for a voice that only knows the language's own script: digits, codes and Latin words written out."""
        def email(m: re.Match[str]) -> str:
            at = {"hi": "एट", "kn": "ಎಟ್", "ml": "അറ്റ്", "te": "ఎట్", "ta": "அட்"}[lang]
            dot = {"hi": "डॉट", "kn": "ಡಾಟ್", "ml": "ഡോട്ട്", "te": "డాట్", "ta": "டாட்"}[lang]
            local, _, domain = m.group(0).partition("@")
            words = lambda s: f" {dot} ".join(latin_to_script(p, lang) for p in re.split(r"[.\-_]", s) if p)  # noqa: E731
            return f"{words(local)} {at} {words(domain)}"

        out = re.sub(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", email, text)
        out = speak_clocks(out, lang)  # "7:30" is a time, not the digits 7, 3, 0
        out = re.sub(r"\d+", lambda m: " ".join(DIGIT_WORDS[lang][int(d)] for d in m.group(0)), out)

        def latin_word(m: re.Match[str]) -> str:
            w = m.group(0)
            return spell_letters(w, lang) if (w.isupper() and len(w) <= 6) else latin_to_script(w, lang)

        out = re.sub(r"[A-Za-z]+", latin_word, out)
        return re.sub(r"\s+", " ", out).strip()

    def for_voice(self, text: str, lang: str) -> str:
        """Text already on the screen, made ready for the voice: the people's names in script (the way the model
        writes them, not letter by letter), then digits, codes and e-mail addresses spoken out."""
        if lang == "en":
            return text
        skeleton, names, _, _, _ = self._abstract(text)
        if not names:
            return self.spoken(text, lang)
        out = text
        for ref in names.values():
            for title, name in ref.items:
                out = re.sub(rf"(?:(?:Dr|Fr|Prof)\.?\s+)?{re.escape(name)}", lambda _m, n=name: self.book.script(n, lang),
                             out)
        return self.spoken(out, lang)

    # ----------------------------------------------------------------------- buttons

    def _is_name_only(self, text: str) -> bool:
        """"Dr Jossy P George": a person's name, which stays in Latin letters (it is the name on the door)."""
        skeleton, names, _, _, _ = self._abstract(text)
        return bool(names) and re.sub(r"[\s\d.,]+|(?:Dr|Fr|Prof|and|or)\b", "", skeleton) == ""

    def localize_options(self, session_id: str, options: list[str], lang: str) -> list[str]:
        """Buttons in the visitor's language; tapping one sends its English meaning, not its label."""
        if lang == "en" or not options:
            return list(options)
        out, mapping = [], {}
        for opt in options:
            label = opt if self._is_name_only(opt) else self.say(opt, lang).text
            out.append(label)
            mapping[label] = opt
        with self._lock:
            self._options[session_id] = mapping
        return out


@dataclass
class _NameRef:
    """A person (or a list of people) in an English sentence: (title, name) pairs, and how a list is joined."""

    items: list[tuple[str, str]]
    joiner: str | None
    is_list: bool


class _Unsafe(Exception):
    """No alternative the translator gave passed the checks."""
