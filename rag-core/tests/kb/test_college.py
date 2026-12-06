"""Website facts (kb/college.py): loading, fact shape, and the composer's narrowing by topic and programme."""

from __future__ import annotations

from datetime import datetime

import pytest

from rag_core.config import DEFAULT_SETTINGS_PATH, load_settings
from rag_core.contracts import Intent
from rag_core.generation.templates import COLLEGE_SOURCE_NOTE, FactComposer
from rag_core.kb.college import TOPICS, build_college_facts, load_college, topic_of
from rag_core.kb.facts import FactCategory, FactContext, build_facts
from rag_core.nlu.entities import EntityExtractor
from rag_core.nlu.gazetteer import build_gazetteer, load_lexicon
from rag_core.retrieval.bm25 import BM25Index
from rag_core.retrieval.retriever import FactCatalog, Retriever, topic_faculty
from rag_core.scoring.grounding_check import GroundingChecker
from tests.conftest import FakeDense, FakeEmbedder

NOW = datetime(2026, 12, 5, 11, 0)
SETTINGS = load_settings(DEFAULT_SETTINGS_PATH)


@pytest.fixture(scope="module")
def college():
    return load_college(SETTINGS.paths.college_yaml)


def test_the_website_file_loads_completely(college):
    assert len(college.facts) >= 60 and college.skipped == []
    assert {e.topic for e in college.facts} <= set(TOPICS)
    assert all(e.source.startswith(("https://christuniversity.in", "http://library.christuniversity.in"))
               for e in college.facts)


def test_bad_entries_are_skipped_and_reported(tmp_path):
    path = tmp_path / "college.yaml"
    path.write_text("facts:\n"
                    "  - {id: a, topic: fees, text: 'MCA fee is 1 INR.', source: 'https://x'}\n"
                    "  - {id: b, topic: weather, text: 'Sunny.', source: 'https://x'}\n"
                    "  - {id: c, topic: fees, text: 'No source.'}\n"
                    "  - {id: a, topic: fees, text: 'Again.', source: 'https://x'}\n", encoding="utf-8")
    kb = load_college(path)
    assert [e.id for e in kb.facts] == ["a"] and len(kb.skipped) == 3
    assert load_college(tmp_path / "missing.yaml").facts == []


def test_facts_are_spoken_as_written_with_their_source(college):
    facts = build_college_facts(college)
    fee = next(f for f in facts if f.fact_id == "college:fees:fees-msc-aiml")
    assert fee.category == FactCategory.COLLEGE_INFO and fee.verified
    assert "2,45,000 INR" in fee.text and fee.source_file == "https://christuniversity.in/courses/NjIx"
    assert "AIML" in fee.keywords  # visitors' short name, for search only
    assert topic_of(fee.fact_id) == "fees" and topic_of("faculty:x:profile") == ""


def test_without_the_file_the_facts_are_unchanged(entity_kb):
    kb, glossary, faculty_only = entity_kb
    ctx = FactContext(glossary, "data/kb/glossary.yaml", SETTINGS.kb.home_block, SETTINGS.kb.home_floor,
                      SETTINGS.facts.include_unverified_expansions)
    assert build_facts(kb, ctx) == faculty_only
    assert build_facts(kb, ctx, college=load_college(None)) == faculty_only


@pytest.fixture(scope="module")
def ask(entity_kb, college):
    kb, glossary, _ = entity_kb
    ctx = FactContext(glossary, "data/kb/glossary.yaml", SETTINGS.kb.home_block, SETTINGS.kb.home_floor,
                      SETTINGS.facts.include_unverified_expansions)
    facts = build_facts(kb, ctx, college=college)
    lexicon = load_lexicon(SETTINGS.paths.entity_lexicon)
    gazetteer = build_gazetteer(kb, glossary, lexicon, facts)
    bm25 = BM25Index.build([f.fact_id for f in facts], [" ".join([f.text, *f.keywords]) for f in facts],
                           k1=SETTINGS.retrieval.bm25_k1, b=SETTINGS.retrieval.bm25_b)
    retriever = Retriever(FactCatalog(facts, topic_faculty(gazetteer)), FakeDense(facts), bm25, FakeEmbedder(),
                          SETTINGS.retrieval)
    extractor = EntityExtractor.from_settings(SETTINGS, gazetteer=gazetteer)
    composer, checker = FactComposer(SETTINGS.generation), GroundingChecker(extractor)

    def run(question):
        mentions = extractor.extract(question, now=NOW).mentions
        retrieved = retriever.retrieve(question, Intent.COLLEGE_INFO, mentions)
        draft = composer.compose(question, Intent.COLLEGE_INFO, mentions, retrieved, NOW)
        grounding = checker.check(draft, retrieved, question=question, question_mentions=mentions,
                                  intent=Intent.COLLEGE_INFO)
        return draft, grounding

    return run


def test_a_programmes_fee_is_its_own_never_another(ask):
    draft, grounding = ask("What is the fee for MSc AIML?")
    assert draft.answerable and grounding.passed, grounding.issues
    assert "2,45,000" in draft.answer and "2,42,000" not in draft.answer  # not MCA's
    assert draft.answer.endswith(COLLEGE_SOURCE_NOTE)
    draft, _ = ask("how much is the MCA fee")
    assert "2,42,000" in draft.answer and "2,45,000" not in draft.answer


def test_phd_in_ai_is_not_the_msc(ask):
    draft, _ = ask("PhD in AI fees")
    assert draft.cited_fact_ids == ["college:fees:fees-phd-ai"]


def test_a_programme_the_website_facts_lack_is_declined(ask):
    for q in ("fees for BTech", "MBA fees"):
        draft, grounding = ask(q)
        assert not draft.answerable and draft.cited_fact_ids == [] and grounding.passed, q


def test_topic_narrows_the_statements(ask):
    draft, _ = ask("is there a hostel for girls")
    assert draft.cited_fact_ids == ["college:hostel:hostel-nearby-female"]
    draft, _ = ask("hostel fees for first year")
    assert all(i.startswith("college:hostel:") for i in draft.cited_fact_ids)


def test_names_quoted_from_a_website_statement_are_grounded(ask):
    draft, grounding = ask("anti ragging contact")
    assert "Ms Ashly George" in draft.answer and grounding.passed, grounding.issues


def test_where_and_when_without_a_place_or_date_decline(ask):
    for q in ("where is the examination office", "Where is the hostel office?", "When will the semester results come out?"):
        draft, _ = ask(q)
        assert not draft.answerable and draft.cited_fact_ids == [], q
    draft, _ = ask("where is the admissions office")
    assert draft.answerable and "Hosur Road" in draft.answer


def test_a_question_sharing_no_word_with_any_statement_is_declined(ask):
    draft, _ = ask("What is CPCG?")
    assert not draft.answerable
