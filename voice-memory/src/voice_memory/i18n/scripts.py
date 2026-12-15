"""Moving between Latin letters and the Indian scripts, with no third-party package.

Used for three things: matching a name said in Kannada to one in the faculty sheet (by sound), writing a name in script
so a voice can read it, and spelling out letters and digits for a voice that only knows the language's own script.

Hindi, Telugu, Kannada, Malayalam and Tamil are all laid out in Unicode in the same order (the layout of ISCII), so a
letter's position inside its 128-code-point block means the same thing in every script: offset 0x15 is "ka" in all five.
One table of offsets therefore serves them all; only the block's starting code point differs.
"""

from __future__ import annotations

import re

BASE = {"hi": 0x0900, "ta": 0x0B80, "te": 0x0C00, "kn": 0x0C80, "ml": 0x0D00}

# ---- reading a script: offset -> sound (long/short vowels and retroflex/dental pairs are merged: English names do not
#      distinguish them, and the comparison with a name in the sheet is by sound)
_VOWEL = {0x05: "a", 0x06: "a", 0x07: "i", 0x08: "i", 0x09: "u", 0x0A: "u", 0x0B: "ri", 0x0D: "e", 0x0E: "e", 0x0F: "e",
          0x10: "ai", 0x11: "o", 0x12: "o", 0x13: "o", 0x14: "au"}
_CONS = {0x15: "k", 0x16: "kh", 0x17: "g", 0x18: "gh", 0x19: "n", 0x1A: "ch", 0x1B: "chh", 0x1C: "j", 0x1D: "jh",
         0x1E: "n", 0x1F: "t", 0x20: "th", 0x21: "d", 0x22: "dh", 0x23: "n", 0x24: "t", 0x25: "th", 0x26: "d",
         0x27: "dh", 0x28: "n", 0x29: "n", 0x2A: "p", 0x2B: "ph", 0x2C: "b", 0x2D: "bh", 0x2E: "m", 0x2F: "y",
         0x30: "r", 0x31: "r", 0x32: "l", 0x33: "l", 0x34: "zh", 0x35: "v", 0x36: "sh", 0x37: "sh", 0x38: "s", 0x39: "h"}
_MATRA = {0x3E: "a", 0x3F: "i", 0x40: "i", 0x41: "u", 0x42: "u", 0x43: "ri", 0x45: "e", 0x46: "e", 0x47: "e",
          0x48: "ai", 0x49: "o", 0x4A: "o", 0x4B: "o", 0x4C: "au"}
_NASAL = {0x01, 0x02}  # candrabindu, anusvara
_VIRAMA = 0x4D
_CHILLU = {0x0D7A: "n", 0x0D7B: "n", 0x0D7C: "r", 0x0D7D: "l", 0x0D7E: "l", 0x0D7F: "k"}  # Malayalam final consonants


def _script_of_char(ch: str) -> tuple[str, int] | None:
    o = ord(ch)
    for lang, base in BASE.items():
        if base <= o < base + 0x80:
            return lang, o - base
    return None


def to_latin(text: str, lang: str = "") -> str:
    """How an Indian-script word sounds, in plain lower-case Latin letters: "ನಿಶಾ" -> "nisha", "வர்கீஸ்" -> "vargis"."""
    out: list[str] = []
    pending = False  # a consonant was just written and may still take its inherent "a"
    for ch in text:
        if ord(ch) in _CHILLU:
            if pending:
                out.append("a")
            out.append(_CHILLU[ord(ch)])
            pending = False
            continue
        found = _script_of_char(ch)
        if found is None:
            if pending:
                out.append("a")
                pending = False
            if ch.isascii() and ch.isalpha():
                out.append(ch.lower())
            continue
        _, off = found
        if off in _CONS:
            if pending:
                out.append("a")
            out.append(_CONS[off])
            pending = True
        elif off in _MATRA:
            out.append(_MATRA[off])
            pending = False
        elif off == _VIRAMA:
            pending = False
        elif off in _VOWEL:
            if pending:
                out.append("a")
            out.append(_VOWEL[off])
            pending = False
        elif off in _NASAL:
            if pending:
                out.append("a")
                pending = False
            out.append("m")
        else:  # visarga, nukta, marks, digits
            if pending and off not in (0x3C, 0x3B):
                out.append("a")
                pending = False
    if pending:
        out.append("a")
    return re.sub(r"[^a-z]", "", "".join(out))


def fold_tamil(latin: str) -> str:
    """Tamil writes one letter for k/g, ch/j/s, t/d and p/b, so "dipa" and "tipa" are the same word there."""
    out = latin.replace("sh", "s").replace("ch", "s").replace("j", "s").replace("c", "s")
    return out.translate(str.maketrans({"g": "k", "d": "t", "b": "p", "z": "s"}))


# ---- writing a script from Latin letters (English spelling, roughly)
_L_VOWEL = {"a": 0x05, "aa": 0x06, "i": 0x07, "ee": 0x08, "u": 0x09, "oo": 0x0A, "e": 0x0F, "ai": 0x10, "o": 0x13, "au": 0x14}
_L_MATRA = {"a": None, "aa": 0x3E, "i": 0x3F, "ee": 0x40, "u": 0x41, "oo": 0x42, "e": 0x47, "ai": 0x48, "o": 0x4B, "au": 0x4C}
# English "t" and "d" are written with the retroflex letters in India (ಡಾಕ್ಟರ್); "th"/"dh" with the dental ones
_L_CONS = {"k": 0x15, "kh": 0x16, "g": 0x17, "gh": 0x18, "ng": 0x19, "ch": 0x1A, "j": 0x1C, "jh": 0x1D, "t": 0x1F,
           "d": 0x21, "th": 0x25, "dh": 0x27, "n": 0x28, "p": 0x2A, "f": 0x2B, "ph": 0x2B, "b": 0x2C, "bh": 0x2D,
           "m": 0x2E, "y": 0x2F, "r": 0x30, "l": 0x32, "v": 0x35, "w": 0x35, "sh": 0x36, "s": 0x38, "h": 0x39,
           "z": 0x1C, "c": 0x15, "q": 0x15, "x": 0x15}
_TAMIL_HAS = {0x15, 0x19, 0x1A, 0x1C, 0x1E, 0x1F, 0x23, 0x24, 0x28, 0x29, 0x2A, 0x2E, 0x2F, 0x30, 0x31, 0x32, 0x33, 0x34,
              0x35, 0x36, 0x37, 0x38, 0x39}
_TAMIL_SUB = {0x16: 0x15, 0x17: 0x15, 0x18: 0x15, 0x1D: 0x1C, 0x20: 0x1F, 0x21: 0x1F, 0x22: 0x1F, 0x25: 0x24,
              0x26: 0x24, 0x27: 0x24, 0x2B: 0x2A, 0x2C: 0x2A, 0x2D: 0x2A}
_TOKEN = re.compile(r"chh|ch|kh|gh|jh|th|dh|sh|ph|bh|ng|aa|ee|ii|oo|uu|ai|au|ou|ea|[a-z]")


def _cp(lang: str, off: int) -> str:
    if lang == "ta" and off not in _TAMIL_HAS and off not in (0x3E, 0x3F, 0x40, 0x41, 0x42, 0x46, 0x47, 0x48, 0x4A, 0x4B,
                                                              0x4C, 0x4D) and off >= 0x15:
        off = _TAMIL_SUB.get(off, off)
    return chr(BASE[lang] + off)


def latin_to_script(text: str, lang: str, _initials: bool = True) -> str:
    """A rough rendering of a Latin-letter name in an Indian script. Used for the voice when no better spelling is known
    (the translation model's own spelling of a name is preferred, see ``interpreter.NameBook``)."""
    if lang not in BASE:
        return text
    words = []
    for word in re.findall(r"[A-Za-z]+", text):
        w = word.lower()
        if len(w) == 1 and _initials:  # an initial: said by its letter name
            words.append(spell_letters(word.upper(), lang))
            continue
        w = re.sub(r"(.)\1+", r"\1", w) if not re.search(r"ee|oo", w) else w  # double letters
        if len(w) > 3 and w.endswith("e") and w[-2] not in "aeiou":
            w = w[:-1]  # a silent final e: "Jose", "Varghese"
        toks = _TOKEN.findall(w.replace("ii", "ee").replace("uu", "oo").replace("ou", "u").replace("ea", "ee"))
        out, i = [], 0
        while i < len(toks):
            tok = toks[i]
            if tok in _L_VOWEL:  # a vowel with no consonant before it
                out.append(_cp(lang, _L_VOWEL[tok]))
                i += 1
                continue
            cons = _L_CONS.get(tok)
            if cons is None:
                i += 1
                continue
            out.append(_cp(lang, cons))
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if nxt in _L_MATRA:
                matra = _L_MATRA[nxt]
                if nxt == "a" and i + 2 == len(toks) and len(w) > 3:
                    matra = 0x3E  # a name ending in -a is said with a long final ā: Deepa, Nisha, Kavitha
                if matra is not None:
                    out.append(_cp(lang, matra))
                i += 2
            else:
                out.append(_cp(lang, _VIRAMA))  # consonant cluster or word end: no vowel
                i += 1
        words.append("".join(out))
    return " ".join(words)


# English letter names as people say them, so "DSA" is read letter by letter in any of the scripts
_LETTER_SOUNDS = {
    "A": "e", "B": "bee", "C": "see", "D": "dee", "E": "ee", "F": "ef", "G": "jee", "H": "aych", "I": "ai", "J": "je",
    "K": "ke", "L": "el", "M": "em", "N": "en", "O": "o", "P": "pee", "Q": "kyoo", "R": "aar", "S": "es", "T": "tee",
    "U": "yoo", "V": "vee", "W": "dabalyoo", "X": "eks", "Y": "wai", "Z": "zed",
}


def spell_letters(text: str, lang: str) -> str:
    parts = []
    for ch in text:
        if ch.upper() in _LETTER_SOUNDS:
            parts.append(latin_to_script(_LETTER_SOUNDS[ch.upper()], lang, _initials=False))
        elif ch.isdigit():
            parts.append(DIGIT_WORDS[lang][int(ch)])
    return " ".join(parts)


DIGIT_WORDS: dict[str, list[str]] = {
    "hi": ["शून्य", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ"],
    "kn": ["ಸೊನ್ನೆ", "ಒಂದು", "ಎರಡು", "ಮೂರು", "ನಾಲ್ಕು", "ಐದು", "ಆರು", "ಏಳು", "ಎಂಟು", "ಒಂಬತ್ತು"],
    "ml": ["പൂജ്യം", "ഒന്ന്", "രണ്ട്", "മൂന്ന്", "നാല്", "അഞ്ച്", "ആറ്", "ഏഴ്", "എട്ട്", "ഒമ്പത്"],
    "te": ["సున్నా", "ఒకటి", "రెండు", "మూడు", "నాలుగు", "ఐదు", "ఆరు", "ఏడు", "ఎనిమిది", "తొమ్మిది"],
    "ta": ["பூஜ்ஜியம்", "ஒன்று", "இரண்டு", "மூன்று", "நான்கு", "ஐந்து", "ஆறு", "ஏழு", "எட்டு", "ஒன்பது"],
}
