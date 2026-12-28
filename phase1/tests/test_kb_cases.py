"""Word search on made-up facts, asked in English, Hinglish and Hindi. Each language must find the right fact
in the top 5 for at least 70% of its questions. Data: tests/kb_cases.json."""

import json
from pathlib import Path

import kb_ontology
import kb_store

HERE = Path(__file__).resolve().parent
CASES = json.loads((HERE / "kb_cases.json").read_text(encoding="utf-8"))
T0 = 1_767_000_000.0
TARGET = 70   # percent, per language


def test_cases_are_made_up_and_well_formed():
    facts = {f["id"]: f for f in CASES["facts"]}
    assert len(facts) == len(CASES["facts"]) >= 20
    for f in CASES["facts"]:
        p = f["parsed"]
        assert p["link"] in kb_ontology.LINKS
        assert p["subject"]["type"] in kb_ontology.TYPES
        assert p["object"]["type"] in kb_ontology.TYPES
        assert f["said"].strip()
    for q in CASES["questions"]:
        assert q["fact"] in facts
        assert q["text"] != facts[q["fact"]]["said"]


def test_at_least_twenty_questions_in_each_language():
    counts = {}
    for q in CASES["questions"]:
        counts[q["lang"]] = counts.get(q["lang"], 0) + 1
    assert set(counts) == {"en", "hinglish", "hi"}
    assert all(n >= 20 for n in counts.values()), counts


def test_word_search_finds_the_right_fact_in_the_top_five_in_each_language():
    fact_ids = {}
    for i, f in enumerate(CASES["facts"]):
        fact = kb_store.remember(f["parsed"], f["said"], now=T0 + i)
        fact_ids[f["id"]] = fact.id

    hits, totals, misses = {}, {}, []
    for q in CASES["questions"]:
        lang = q["lang"]
        totals[lang] = totals.get(lang, 0) + 1
        top = [f.id for f in kb_store.search(q["text"], limit=5)]
        if fact_ids[q["fact"]] in top:
            hits[lang] = hits.get(lang, 0) + 1
        else:
            misses.append(f'{lang} {q["fact"]}: {q["text"]}')

    percent = {lang: round(100 * hits.get(lang, 0) / totals[lang]) for lang in totals}
    print("\nword search, right fact in top 5:", ", ".join(
        f"{lang} {percent[lang]}% ({hits.get(lang, 0)} of {totals[lang]})" for lang in sorted(totals)))
    for lang in totals:
        assert percent[lang] >= TARGET, f"{lang} below {TARGET}%: " + "; ".join(
            m for m in misses if m.startswith(lang + " "))
