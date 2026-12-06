"""University-wide facts from the official website: fees, admissions, hostel, scholarships, library, exams, campus.

Source: ``paths.college_yaml`` (default ``data/raw/college_info.yaml``), collected from christuniversity.in. Each
entry is one short statement copied from a page of the website, with that page's URL:

```yaml
retrieved_on: 2026-12-05
verified_by: "christuniversity.in (official website)"
facts:
  - id: fees-msc-aiml
    topic: fees
    subject: "MSc Artificial Intelligence and Machine Learning"
    text: "One or two sentences, numbers exactly as the website states them."
    source: "https://christuniversity.in/..."
```

Golden rule, as for the other sources: the text is spoken as written and never completed from a pattern. An entry
without ``text`` or ``source`` is skipped and reported. Fees and dates change every year, so every answer says it is
from the website and the visitor should confirm with the office.

Updating needs no retraining: edit the file, then ``just index`` or ``POST /reload-kb``.
Fact ids: ``college:<topic>:<id>``, category ``college_info``.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

from rag_core.kb.facts import Fact, FactCategory
from rag_core.kb.parsing import slugify

# Topics a statement can have, and the question words that ask about each (the composer keeps only statements on
# the topics asked about). Words are matched after the composer's synonyms ("located" -> "address").
TOPICS = {
    "fees": ["fee", "fees", "cost", "costs", "tuition", "pay", "payment", "amount", "charges", "price", "expensive"],
    "admissions": ["admission", "admissions", "apply", "application", "applications", "eligibility", "eligible",
                   "entrance", "selection", "cutoff", "deadline", "last date", "interview", "join"],
    "programme": ["programme", "programmes", "program", "programs", "course", "courses", "duration", "degree",
                  "how long", "how many years"],
    "contact": ["contact", "phone", "email", "number", "call", "enquiry", "helpline", "address", "postal", "office"],
    "campus": ["campus"],
    "hostel": ["hostel", "hostels", "accommodation", "residence", "stay", "dining", "mess"],
    "library": ["library", "books"],
    "scholarship": ["scholarship", "scholarships", "fellowship", "freeship", "financial aid"],
    "examination": ["exam", "exams", "examination", "examinations", "results", "evaluation", "coe"],
    "anti_ragging": ["ragging", "harassment"],
    "transport": ["transport", "bus", "metro", "parking", "reach", "directions", "airport", "station", "majestic",
                  "route"],
}


# short names visitors use for the programmes, added as search keywords (BM25) to statements whose subject names them
SUBJECT_ALIASES = {
    "artificial intelligence and machine learning": ["AIML", "AI ML", "MSAIM", "MSc AIML"],
    "master of computer applications": ["MCA"],
    "bachelor of computer applications": ["BCA"],
    "computer science and applications": ["CSA", "MSc CS", "MSc Computer Science"],
    "doctor of philosophy": ["PhD"],
    "data science": ["MSc DS"],
}


class CollegeEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    topic: str
    subject: str = ""
    text: str = ""
    source: str = ""


class CollegeKB(BaseModel):
    model_config = ConfigDict(extra="ignore")

    retrieved_on: date | None = None
    verified_by: str = "christuniversity.in (official website)"
    facts: list[CollegeEntry] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list, description="entries not loaded, and why")


def load_college(path: Path | None) -> CollegeKB:
    """The website facts; an empty KB when the file is missing (those questions then escalate)."""
    if path is None or not path.exists():
        return CollegeKB()
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    kb = CollegeKB.model_validate({k: v for k, v in raw.items() if k != "facts"})
    seen: set[str] = set()
    for item in raw.get("facts") or []:
        try:
            entry = CollegeEntry.model_validate(item)
        except Exception as exc:  # noqa: BLE001 - one bad entry must not drop the rest
            kb.skipped.append(f"{item!r}: {exc}")
            continue
        if entry.topic not in TOPICS:
            kb.skipped.append(f"{entry.id}: unknown topic {entry.topic!r} (one of {', '.join(TOPICS)})")
        elif not entry.text.strip() or not entry.source.strip():
            kb.skipped.append(f"{entry.id}: no text or no source URL")
        elif (key := f"{entry.topic}:{slugify(entry.id)}") in seen:
            kb.skipped.append(f"{entry.id}: duplicate id")
        else:
            seen.add(key)
            kb.facts.append(entry)
    return kb


def load_college_from_settings(settings) -> CollegeKB:
    return load_college(settings.paths.college_yaml)


def build_college_facts(kb: CollegeKB) -> list[Fact]:
    out = []
    for e in kb.facts:
        text = " ".join(e.text.split())
        if not text.endswith((".", "!", "?")):
            text += "."
        out.append(Fact(
            fact_id=f"college:{e.topic}:{slugify(e.id)}",
            category=FactCategory.COLLEGE_INFO,
            text=text,
            subject_code=e.topic,  # the topic, for the composer's filter
            verified=True,  # straight from the official website, as written
            source_file=e.source,
            keywords=[*TOPICS[e.topic], *e.subject.split(),
                      *(a for name, aliases in SUBJECT_ALIASES.items() if name in e.subject.casefold() for a in aliases)],
        ))
    return out


def topic_of(fact_id: str) -> str:
    """'college:fees:msc-aiml' -> 'fees'."""
    parts = fact_id.split(":")
    return parts[1] if len(parts) >= 3 and parts[0] == "college" else ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check the website facts file and list what would be loaded.")
    parser.add_argument("path", nargs="?", type=Path, default=None)
    args = parser.parse_args(argv)
    if args.path is None:
        from rag_core.config import get_settings

        args.path = get_settings().paths.college_yaml
    kb = load_college(args.path)
    counts: dict[str, int] = {}
    for e in kb.facts:
        counts[e.topic] = counts.get(e.topic, 0) + 1
    print(f"{len(kb.facts)} facts from {args.path} (retrieved {kb.retrieved_on}): "
          + ", ".join(f"{t} {n}" for t, n in sorted(counts.items())))
    for s in kb.skipped:
        print(f"skipped: {s}")
    return 1 if kb.skipped else 0


if __name__ == "__main__":
    sys.exit(main())
