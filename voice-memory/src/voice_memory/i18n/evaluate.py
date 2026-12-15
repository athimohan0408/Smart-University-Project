"""How accurate is the multilingual receptionist? Run real questions in all five languages through the real pipeline.

    python -m voice_memory.i18n.evaluate            # needs rag-core running (just serve); loads the translator (~20 s)
    python -m voice_memory.i18n.evaluate --lang kn  # one language
    python -m voice_memory.i18n.evaluate --english  # the English version of each question, as the baseline

For each question (``evaluation/multilingual_test.jsonl``) it checks:

- **language**: the language was recognised;
- **understood**: the English question that reached rag-core got the right intent / person / room (or the right escalation),
  i.e. the same as the English version of the question gets;
- **in language**: the answer is written in the visitor's script;
- **kept**: the facts that must survive translation are in the answer: room numbers, e-mail addresses, names;
- **complete**: no sentence had to be left in English because it could not be translated safely.

The questions were written by the developers, not collected from visitors: add real ones as they come (the kiosk logs
them) and have a native speaker review the set. The report says how many there are, so the numbers are not oversold.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

from voice_memory.config import get_settings
from voice_memory.i18n.languages import LANGUAGES, ascii_digits
from voice_memory.i18n.interpreter import Interpreter
from voice_memory.receptionist import Receptionist
from voice_memory.speech.tts import NoTTS, Speaker

TEST = Path(__file__).resolve().parents[3] / "evaluation" / "multilingual_test.jsonl"


def load_cases(path: Path = TEST, lang: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [r for r in rows if lang in (None, r["lang"])]


def in_language(answer: str, lang: str) -> bool:
    """Written in the visitor's script: at least two words of it, and no run of ordinary English words left over.
    (Names, codes and e-mail addresses stay in Latin letters on purpose, so they are not counted against it.)"""
    words = [w for w in re.split(r"\s+", answer) if w and "@" not in w]
    in_script = [w for w in words if Interpreter._script_share(w, lang) > 0.5]
    english = [w for w in words if re.fullmatch(r"[a-z][a-z'\-]*[.,;:!?]?", w)]  # lower-case Latin: English prose, not a name
    return len(in_script) >= 2 and len(english) <= 1


def check(case: dict, turn, english: bool) -> dict[str, bool]:
    exp = case["expect"]
    ids = {e.get("canonical_id") for e in turn.entities}
    understood = all([
        exp.get("intent") in (None, turn.intent),
        exp.get("entity") in (None, *ids),
        exp.get("escalate_reason") in (None, turn.escalate_reason),
    ])
    answer = ascii_digits(turn.answer)
    kept = all(k.casefold() in answer.casefold() for k in exp.get("keep", []))
    lang = "en" if english else case["lang"]
    return {
        "language": turn.language == lang,
        "understood": understood,
        "in_language": english or in_language(turn.answer, lang),
        "kept": kept,
        "complete": english or turn.translation in (None, "full"),
    }


def run(cases: list[dict], english: bool = False) -> tuple[list[dict], Interpreter]:
    from voice_memory.kb import KBView
    from voice_memory.rag_client import make_rag_client

    settings = get_settings()
    settings = settings.model_copy(update={"language": settings.language.model_copy(update={
        "translator": settings.language.translator.model_copy(update={"warmup": False})})})
    kb = KBView.load(settings.kb.faculty_json, settings.kb.gazetteer)
    desk = Receptionist(settings, kb=kb, rag=make_rag_client(settings.rag), stt=None, tts=Speaker(NoTTS(), settings.speech))
    if desk.interp.translator is not None and hasattr(desk.interp.translator, "_load") and not english:
        t0 = time.perf_counter()
        desk.interp.translator._load()
        print(f"translator loaded in {time.perf_counter() - t0:.1f}s", file=sys.stderr)
    results = []
    for i, case in enumerate(cases):
        text = case["en"] if english else case["text"]
        t0 = time.perf_counter()
        turn = desk.handle_text(f"eval-{case['id']}", text, speak=False)
        ms = (time.perf_counter() - t0) * 1000
        checks = check(case, turn, english)
        results.append({"case": case, "turn": turn, "checks": checks, "ok": all(checks.values()), "ms": ms})
        print(f"[{i + 1}/{len(cases)}] {case['id']:5s} {'PASS' if all(checks.values()) else 'FAIL'}  {ms:6.0f} ms", file=sys.stderr)
        desk.new_visitor(f"eval-{case['id']}")
    return results, desk.interp


def report(results: list[dict], english: bool) -> str:
    langs = sorted({r["case"]["lang"] for r in results}, key=lambda c: list(LANGUAGES).index(c))
    lines = ["# Multilingual evaluation", "",
             f"{len(results)} questions ({'English baseline' if english else 'in the visitor language'}), "
             "written by the developers, not by native speakers or visitors: a first measure, not a guarantee.", "",
             "| language | questions | passed | language | understood | in language | facts kept | complete | median ms | p95 ms |",
             "|---|---|---|---|---|---|---|---|---|---|"]

    def row(name: str, rs: list[dict]) -> str:
        n = len(rs)
        pct = lambda k: f"{100 * sum(r['checks'][k] for r in rs) / n:.0f}%"  # noqa: E731
        ms = sorted(r["ms"] for r in rs)
        return (f"| {name} | {n} | {100 * sum(r['ok'] for r in rs) / n:.0f}% | {pct('language')} | {pct('understood')} | "
                f"{pct('in_language')} | {pct('kept')} | {pct('complete')} | {statistics.median(ms):.0f} | "
                f"{ms[min(n - 1, int(0.95 * n))]:.0f} |")

    for lang in langs:
        lines.append(row(f"{LANGUAGES[lang].name} ({lang})", [r for r in results if r["case"]["lang"] == lang]))
    lines.append(row("**all**", results))
    failures = [r for r in results if not r["ok"]]
    lines += ["", f"## Failures ({len(failures)})", ""]
    for r in failures:
        c, t = r["case"], r["turn"]
        bad = [k for k, v in r["checks"].items() if not v]
        lines += [f"- **{c['id']}** ({', '.join(bad)})", f"  - said: {c['text'] if not english else c['en']}",
                  f"  - reached rag-core as: {t.question!r}  (intent {t.intent}, reason {t.escalate_reason})",
                  f"  - answer: {t.answer}", ""]
    return "\n".join(lines) + "\n"


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang")
    ap.add_argument("--english", action="store_true")
    ap.add_argument("--file", default=str(TEST), help="the questions (default: evaluation/multilingual_test.jsonl; "
                    "evaluation/multilingual_heldout.jsonl is the second set, not tuned on)")
    ap.add_argument("--out", default=str(Path(__file__).resolve().parents[3] / "reports" / "multilingual_eval.md"))
    args = ap.parse_args()
    cases = load_cases(Path(args.file), lang=args.lang)
    results, _ = run(cases, english=args.english)
    text = report(results, args.english)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"written: {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
