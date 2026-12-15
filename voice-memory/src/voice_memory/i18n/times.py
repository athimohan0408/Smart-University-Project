"""Times of day, written correctly in each language.

Machine translation gets "1:45 pm" wrong: it renders it as "evening 1:45", drops the "am"/"pm" altogether, or mixes
them up. So a time is never given to the translator. The answer is translated with a neutral number where the time
was, and the time is put back here, with the right word for the part of the day:

    4:00-11:59 morning   12:00-15:59 afternoon   16:00-18:59 evening   19:00-3:59 night

The 12-hour clock with that word ("ಮಧ್ಯಾಹ್ನ 1:45") is how people say a time in all five languages.
"""

from __future__ import annotations

import re

# (morning, afternoon, evening, night), as people say them in speech and on notices
PERIODS: dict[str, tuple[str, str, str, str]] = {
    "hi": ("सुबह", "दोपहर", "शाम", "रात"),
    "kn": ("ಬೆಳಿಗ್ಗೆ", "ಮಧ್ಯಾಹ್ನ", "ಸಂಜೆ", "ರಾತ್ರಿ"),
    "ml": ("രാവിലെ", "ഉച്ചയ്ക്ക്", "വൈകുന്നേരം", "രാത്രി"),
    "te": ("ఉదయం", "మధ్యాహ్నం", "సాయంత్రం", "రాత్రి"),
    "ta": ("காலை", "மதியம்", "மாலை", "இரவு"),
}

# English times in an answer: "1:45 pm", "7:30 am", "10 am", "2.30 PM"
TIME_RE = re.compile(r"\b(\d{1,2})(?:[:.](\d{2}))?\s*([ap])(?:\.m\.|m)(?![a-z])", re.IGNORECASE)


def to_24h(hour: int, minute: int, meridiem: str) -> tuple[int, int]:
    h = hour % 12 + (12 if meridiem.lower().startswith("p") else 0)
    return h, minute


def period_index(h24: int) -> int:
    if 4 <= h24 < 12:
        return 0
    if 12 <= h24 < 16:
        return 1
    if 16 <= h24 < 19:
        return 2
    return 3


def render_time(hour: int, minute: int, meridiem: str, lang: str) -> str:
    """"1:45 pm" -> "ಮಧ್ಯಾಹ್ನ 1:45" (screen form, ASCII digits). English is returned as written."""
    h24, _ = to_24h(hour, minute, meridiem)
    clock = f"{hour}:{minute:02d}"
    if lang not in PERIODS:
        return f"{clock} {meridiem[0].lower()}m"
    return f"{PERIODS[lang][period_index(h24)]} {clock}"


# ---------------------------------------------------------------------------------------------- spoken form
# A voice must say "7:30" as a time ("सुबह सात बजकर तीस मिनट"), not as the digits 7, 3, 0. Hours 1-12 and the minutes in
# fives are written out; any other minute is the tens word plus the unit.

_HOURS: dict[str, list[str]] = {
    "hi": ["एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ", "दस", "ग्यारह", "बारह"],
    "kn": ["ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು", "ಹತ್ತು", "ಹನ್ನೊಂದು", "ಹನ್ನೆರಡು"],
    "ml": ["ഒരു", "രണ്ട്", "മൂന്ന്", "നാല്", "അഞ്ച്", "ആറ്", "ഏഴ്", "എട്ട്", "ഒമ്പത്", "പത്ത്", "പതിനൊന്ന്", "പന്ത്രണ്ട്"],
    "te": ["ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది", "పది", "పదకొండు", "పన్నెండు"],
    "ta": ["ஒரு", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது", "பத்து", "பதினொன்று", "பன்னிரண்டு"],
}

# minutes 5, 10, ... 55
_MINUTES: dict[str, list[str]] = {
    "hi": ["पाँच", "दस", "पंद्रह", "बीस", "पच्चीस", "तीस", "पैंतीस", "चालीस", "पैंतालीस", "पचास", "पचपन"],
    "kn": ["ಐದು", "ಹತ್ತು", "ಹದಿನೈದು", "ಇಪ್ಪತ್ತು", "ಇಪ್ಪತ್ತೈದು", "ಮೂವತ್ತು", "ಮೂವತ್ತೈದು", "ನಲವತ್ತು", "ನಲವತ್ತೈದು", "ಐವತ್ತು", "ಐವತ್ತೈದು"],
    "ml": ["അഞ്ച്", "പത്ത്", "പതിനഞ്ച്", "ഇരുപത്", "ഇരുപത്തിയഞ്ച്", "മുപ്പത്", "മുപ്പത്തിയഞ്ച്", "നാല്പത്", "നാല്പത്തിയഞ്ച്",
           "അമ്പത്", "അമ്പത്തിയഞ്ച്"],
    "te": ["ఐదు", "పది", "పదిహేను", "ఇరవై", "ఇరవై ఐదు", "ముప్పై", "ముప్పై ఐదు", "నలభై", "నలభై ఐదు", "యాభై", "యాభై ఐదు"],
    "ta": ["ஐந்து", "பத்து", "பதினைந்து", "இருபது", "இருபத்தைந்து", "முப்பது", "முப்பத்தைந்து", "நாற்பது", "நாற்பத்தைந்து",
           "ஐம்பது", "ஐம்பத்தைந்து"],
}

_UNITS: dict[str, list[str]] = {  # 1-9, for a minute that is not a multiple of five
    "hi": ["एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"],
    "kn": ["ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು"],
    "ml": ["ഒന്ന്", "രണ്ട്", "മൂന്ന്", "നാല്", "അഞ്ച്", "ആറ്", "ഏഴ്", "എട്ട്", "ഒമ്പത്"],
    "te": ["ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది"],
    "ta": ["ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"],
}


def _minute_words(minute: int, lang: str) -> str:
    if minute % 5 == 0:
        return _MINUTES[lang][minute // 5 - 1]
    tens, unit = divmod(minute, 10)
    return (_MINUTES[lang][tens * 2 - 1] + " " if tens else "") + _UNITS[lang][unit - 1]


def speak_clock(hour: int, minute: int, lang: str) -> str:
    """The clock reading "7:30" as it is said (the part-of-day word, if any, is already in front of it)."""
    h = _HOURS[lang][(hour - 1) % 12]
    m = _minute_words(minute, lang) if minute else ""
    if lang == "hi":
        return f"{h} बजकर {m} मिनट" if m else f"{h} बजे"
    if lang == "kn":
        return f"{h} ಗಂಟೆ {m} ನಿಮಿಷ" if m else f"{h} ಗಂಟೆ"
    if lang == "ml":
        return f"{h} മണി {m} മിനിറ്റ്" if m else f"{h} മണി"
    if lang == "te":
        if hour % 12 == 1:
            return f"ఒక గంట {m} నిమిషాలకు" if m else "ఒంటి గంటకు"
        return f"{h} గంటల {m} నిమిషాలకు" if m else f"{h} గంటలకు"
    return f"{h} மணி {m} நிமிடம்" if m else f"{h} மணி"  # ta


CLOCK_RE = re.compile(r"(?<![\d:.])(\d{1,2}):(\d{2})(?![\d:])")


def speak_clocks(text: str, lang: str) -> str:
    """Every ``h:mm`` in ``text`` written out in words; other numbers are left for the caller."""
    if lang not in _HOURS:
        return text

    def one(m: re.Match[str]) -> str:
        h, mi = int(m.group(1)), int(m.group(2))
        return speak_clock(h, mi, lang) if 0 <= h <= 24 and mi < 60 else m.group(0)

    return CLOCK_RE.sub(one, text)
