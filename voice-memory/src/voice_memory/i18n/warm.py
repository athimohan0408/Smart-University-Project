"""Fill the translation cache ahead of time, so the questions people really ask come back instantly in every language.

Run it once after the service is up (and again after the faculty sheet changes)::

    python -m voice_memory.i18n.warm                       # every language, the common questions, every person
    python -m voice_memory.i18n.warm --langs hi,kn         # only some languages
    python -m voice_memory.i18n.warm --url http://127.0.0.1:8001 --extra my_questions.txt

It asks the running service the common English questions (where is each person's cabin, when can each be met, the
suggestion buttons on the welcome screen ...), then has the service translate each English answer into every language.
The translations are kept in ``data/i18n/translations.jsonl`` (and in the service's memory), so a visitor's question
costs about 0.1 s instead of 3-5 s per sentence.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import httpx

from voice_memory.config import get_settings
from voice_memory.i18n.languages import LANGUAGES
from voice_memory.kb import KBView

COMMON = [
    "Where is Dr Nisha Varghese's cabin?", "Is Dr Deepa V Jose free on Friday?", "Where is room 877?", "Who teaches DSA?",
    "Where is the washroom?", "Where is the lift?", "Where can I find the faculty lounge?", "Who are you?", "Thank you",
]
PER_PERSON = ["Where is {name}'s cabin?", "When can I meet {name}?", "What is {name}'s email?"]


def questions(extra: Path | None = None) -> list[str]:
    settings = get_settings()
    out = list(COMMON)
    if settings.kb.faculty_json.exists():
        kb = KBView.load(settings.kb.faculty_json, settings.kb.gazetteer)
        for person in kb.people.values():
            title = "Dr "
            out += [q.format(name=f"{title}{person.name}") for q in PER_PERSON]
    if extra and extra.exists():
        out += [line.strip() for line in extra.read_text(encoding="utf-8").splitlines() if line.strip()]
    return list(dict.fromkeys(out))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pre-fill the translation cache of a running voice-memory service.")
    ap.add_argument("--url", default="http://127.0.0.1:8001")
    ap.add_argument("--langs", default="", help="comma-separated codes; default: all five Indian languages")
    ap.add_argument("--extra", type=Path, help="a text file with more questions, one per line")
    args = ap.parse_args(argv)
    langs = [x for x in (args.langs.split(",") if args.langs else list(LANGUAGES)) if x and x != "en"]
    sys.stdout.reconfigure(encoding="utf-8")

    with httpx.Client(base_url=args.url, timeout=300) as c:
        try:
            health = c.get("/health").json()
        except httpx.HTTPError as exc:
            print(f"voice-memory is not running at {args.url}: {exc}")
            return 1
        if not health["languages"]["translator_ready"]:
            print("the translator is still loading: wait a minute (or until /health says translator_ready) and run again")
            return 1
        print(f"asking {len(questions(args.extra))} questions in English ...")
        answers: list[str] = []
        for i, q in enumerate(questions(args.extra), 1):
            r = c.post("/turn", json={"session_id": "warm-cache", "text": q, "language": "en", "speak": False})
            r.raise_for_status()
            turn = r.json()
            if turn.get("answer"):
                answers.append(turn["answer"])
            c.post("/session/reset", json={"session_id": "warm-cache"})
        answers = list(dict.fromkeys(answers))
        print(f"{len(answers)} different answers; translating into {', '.join(langs)}")
        for lang in langs:
            start = time.perf_counter()
            for i in range(0, len(answers), 12):
                c.post("/translate/batch", json={"texts": answers[i:i + 12], "language": lang}).raise_for_status()
            print(f"  {lang}: {len(answers)} answers in {time.perf_counter() - start:.0f} s")
    print("done: the answers are now in the cache")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
