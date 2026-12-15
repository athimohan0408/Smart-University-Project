"""The languages the receptionist speaks, and how it recognises which one a visitor is using.

Supported: English, Hindi, Kannada, Malayalam, Telugu and Tamil.

**Typed or transcribed text** is recognised from its *script*. Each of these languages has its own Unicode block, so
a sentence in Kannada script is Kannada with essentially no error, however short it is. Speech-to-text writes in the
script of the language it heard, so a spoken question reaches this module the same way. A sentence that mixes scripts
("where is ಕೊಠಡಿ 874") is the language whose script has the larger share of the letters, from ``min_share`` up.

**Romanized text** (Hindi typed in English letters: "nisha mam ka office kahan hai") has no script to go by. It is
recognised only from a small list of words that are not English and are unmistakable for one language, and only when
at least two of them appear (or one very distinctive word in a short sentence). A wrong guess here would answer in a
language the visitor does not read, so it errs towards English.

Other Indian scripts (Bengali, Gujarati, Punjabi, Odia, Sinhala ...) are recognised as *unsupported* so the visitor can
be told which languages are available instead of being answered in gibberish.

Hindi's script (Devanagari) is also Marathi's and Nepali's: they are answered in Hindi.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str  # ISO 639-1
    name: str  # in English
    native: str  # in its own script, for the language buttons
    nllb: str  # NLLB-200 language tag
    bcp47: str  # for the browser's speech and the HTML lang attribute
    mms: str | None  # Meta MMS-TTS model suffix (facebook/mms-tts-<suffix>)


ENGLISH = Language("en", "English", "English", "eng_Latn", "en-IN", None)
HINDI = Language("hi", "Hindi", "हिन्दी", "hin_Deva", "hi-IN", "hin")
KANNADA = Language("kn", "Kannada", "ಕನ್ನಡ", "kan_Knda", "kn-IN", "kan")
MALAYALAM = Language("ml", "Malayalam", "മലയാളം", "mal_Mlym", "ml-IN", "mal")
TELUGU = Language("te", "Telugu", "తెలుగు", "tel_Telu", "te-IN", "tel")
TAMIL = Language("ta", "Tamil", "தமிழ்", "tam_Taml", "ta-IN", "tam")

LANGUAGES: dict[str, Language] = {l.code: l for l in (ENGLISH, HINDI, KANNADA, MALAYALAM, TELUGU, TAMIL)}

# (first code point, last code point, language code or None for a script we do not support)
_SCRIPTS: list[tuple[int, int, str | None, str]] = [
    (0x0900, 0x097F, "hi", "Devanagari"),
    (0xA8E0, 0xA8FF, "hi", "Devanagari"),
    (0x0C80, 0x0CFF, "kn", "Kannada"),
    (0x0D00, 0x0D7F, "ml", "Malayalam"),
    (0x0C00, 0x0C7F, "te", "Telugu"),
    (0x0B80, 0x0BFF, "ta", "Tamil"),
    (0x0980, 0x09FF, None, "Bengali"),
    (0x0A00, 0x0A7F, None, "Gurmukhi"),
    (0x0A80, 0x0AFF, None, "Gujarati"),
    (0x0B00, 0x0B7F, None, "Odia"),
    (0x0D80, 0x0DFF, None, "Sinhala"),
    (0x0600, 0x06FF, None, "Arabic"),
    (0x0400, 0x04FF, None, "Cyrillic"),
    (0x4E00, 0x9FFF, None, "Chinese"),
]

# Indic digits -> ASCII, so room numbers and times mean the same in every language
_DIGIT_BLOCKS = [0x0966, 0x09E6, 0x0A66, 0x0AE6, 0x0B66, 0x0BE6, 0x0C66, 0x0CE6, 0x0D66]
_DIGITS = {base + i: str(i) for base in _DIGIT_BLOCKS for i in range(10)}
_DIGITS.update({0x06F0 + i: str(i) for i in range(10)})  # extended Arabic-Indic, sometimes used with Urdu


def ascii_digits(text: str) -> str:
    return text.translate(_DIGITS)


def _script_of(ch: str) -> tuple[str | None, str] | None:
    o = ord(ch)
    for lo, hi, code, name in _SCRIPTS:
        if lo <= o <= hi:
            return code, name
    return None


@dataclass(frozen=True)
class Detection:
    language: str  # a supported code; "en" when unsure
    confidence: float  # 0-1
    method: str  # script | romanized | latin | empty | unsupported
    unsupported_script: str | None = None  # e.g. "Bengali"

    @property
    def sure(self) -> bool:
        return self.method in ("script", "romanized")


# Words that are NOT English and point to one language. Lower case. A word listed for two languages is left out of both.
_ROMAN: dict[str, frozenset[str]] = {
    "hi": frozenset("""kahan kahaan hai hain kaise kaisa kaisi kab kya kaun kitna kitne mujhe mera meri mere aap aapka aapki
        chahiye batao bataiye bataye dikhao dikhaiye kripya namaste shukriya dhanyavad dhanyavaad kamra daftar abhi nahi
        nahin milna milne hoon hun""".split()),
    "kn": frozenset("""illi alli elli ellide ellidhe yelli yellide beku bekagide bekku hegide hege yaavaga yaaru yenu
        nanage nimma nanna gottilla gottu dayavittu namaskara dhanyavadagalu iddare idhare hogabeku sigutte""".split()),
    "ta": frozenset("""enga engey enge irukku irukkum irukkirathu eppadi eppo eppodhu enna venum vendum sollunga nanri vanakkam
        enakku ungal ungalukku unga neenga evlo evvalavu irukkaanga irukkar irukkara poganum paakanum""".split()),
    "te": frozenset("""ekkada ekkadundi undi unnaru unnara eppudu emiti evaru kavali cheppandi chupinchandi dhanyavadalu naaku
        meeru nenu vellali kalavali cheppu ledu unda""".split()),
    "ml": frozenset("""evide evideyaanu aanu enthaanu entha engane eppol aaranu aaraanu venam venamo parayoo parayamo nandi
        enikku ningal njan ente undu unde kaanan kananam kaanikku""".split()),
}
# the most distinctive ones: enough on their own in a short sentence
_ROMAN_STRONG = {"kahan", "kahaan", "kaise", "ellide", "yelli", "enga", "engey", "irukku", "ekkada", "evide", "evideyaanu", "undi"}
_ENGLISH_WORDS = frozenset("""the a an is are was were be been am do does did can could will would should may might what where when who
    whom which how why i you he she it we they me him her us them my your his its our their this that these those of in on at to
    for from with by about please tell show find give get want need meet room office cabin floor sir madam dr free today tomorrow
    yes no ok okay hello hi thanks thank and or not any there here""".split())
_WORD = re.compile(r"[a-z]+")


def romanized_language(text: str) -> tuple[str, float] | None:
    """Hindi, Kannada, Tamil, Telugu or Malayalam typed in English letters; None when it looks like English."""
    words = _WORD.findall(text.casefold())
    if not words:
        return None
    hits = {code: {w for w in words if w in lex} for code, lex in _ROMAN.items()}
    ranked = sorted(((len(h), code) for code, h in hits.items() if h), reverse=True)
    if not ranked:
        return None
    count, code = ranked[0]
    if len(ranked) > 1 and ranked[1][0] == count:
        return None  # a tie: do not guess
    english = sum(1 for w in words if w in _ENGLISH_WORDS)
    strong = bool(hits[code] & _ROMAN_STRONG)
    if count >= 2 or (strong and len(words) <= 8 and english <= len(words) // 2):
        return code, min(0.9, 0.55 + 0.15 * count)
    return None


def detect(text: str, *, min_share: float = 0.3, romanized: bool = True) -> Detection:
    """Which language is this text in?"""
    counts: dict[str, int] = {}
    unsupported: dict[str, int] = {}
    latin = 0
    for ch in text:
        if ch.isspace() or ch.isdigit():
            continue
        cat = unicodedata.category(ch)
        if not (cat[0] in "LM"):
            continue
        found = _script_of(ch)
        if found is not None:
            code, name = found
            if code is None:
                unsupported[name] = unsupported.get(name, 0) + 1
            else:
                counts[code] = counts.get(code, 0) + 1
        elif "a" <= ch.casefold() <= "z" or "À" <= ch <= "ɏ":
            latin += 1
    letters = latin + sum(counts.values()) + sum(unsupported.values())
    if letters == 0:
        return Detection("en", 0.0, "empty")
    if counts:
        code, n = max(counts.items(), key=lambda kv: kv[1])
        share = n / letters
        if share >= min_share:
            return Detection(code, round(share, 3), "script")
    if unsupported:
        name, n = max(unsupported.items(), key=lambda kv: kv[1])
        if n / letters >= min_share:
            return Detection("en", round(n / letters, 3), "unsupported", name)
    if romanized and latin:
        if (r := romanized_language(text)) is not None:
            return Detection(r[0], r[1], "romanized")
    return Detection("en", 1.0 if latin else 0.0, "latin")


def language(code: str | None) -> Language:
    return LANGUAGES.get((code or "en").lower(), ENGLISH)
