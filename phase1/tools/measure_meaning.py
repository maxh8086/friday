"""
Measures meaning search on the made-up cases, with the real embedding model. Needs the model file in data\\models\\
and the llama-server program. NOT part of the test suite: run it by hand, once, after the model is in place.

    .venv\\Scripts\\python.exe tools\\measure_meaning.py

It starts the embedding server with kb_embed, loads the facts into a TEMPORARY database (never data\\memory.db),
prints the results, and stops the server it started.
"""

import json
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import kb_embed    # noqa: E402
import kb_search   # noqa: E402
import kb_store    # noqa: E402

TESTS = HERE / "tests"
CASE_FILES = [TESTS / "kb_cases.json", TESTS / "kb_paraphrase_cases.json"]
THRESHOLDS = [round(0.25 + 0.05 * i, 2) for i in range(7)]     # 0.25 to 0.55
T0 = 1_767_000_000.0
EMBED_TIMEOUT = 10.0          # generous here: this tool measures quality and time, not the reply's limit
START_WAIT = 120              # seconds for the server to answer its health check


def wait_ready():
    kb_embed.ensure_started()
    deadline = time.monotonic() + START_WAIT
    while time.monotonic() < deadline:
        if kb_embed.ready():
            return True
        time.sleep(1)
    return False


def dot(a, b):
    """Cosine similarity of two unit vectors."""
    return sum(x * y for x, y in zip(a, b))


class Meaning:
    """Holds the fact vectors this run made, so similarities are computed here and kb_store only ranks."""

    def __init__(self):
        self.ids = {}        # case fact id -> memory id
        self.vectors = {}    # memory id -> unit vector

    def load(self, cases):
        facts = cases["facts"]
        for i, fact in enumerate(facts):
            self.ids[fact["id"]] = kb_store.remember(fact["parsed"], fact["said"], now=T0 + i).id
        vectors = kb_embed.embed([f["said"] for f in facts], "document", EMBED_TIMEOUT)
        if vectors is None:
            raise RuntimeError("embedding the facts failed")
        for fact, vec in zip(facts, vectors):
            self.vectors[self.ids[fact["id"]]] = vec
        kb_store.save_vectors([(self.ids[f["id"]], v, False) for f, v in zip(facts, vectors)])

    def matches(self, text):
        """([(memory id, similarity)] best first, Fact list, seconds) for one question, no threshold."""
        started = time.perf_counter()
        vec = kb_embed.embed([text], "query", EMBED_TIMEOUT)
        if not vec:
            return [], [], time.perf_counter() - started
        found = kb_store.search_meaning(vec[0], limit=10, min_similarity=-1.0)
        seconds = time.perf_counter() - started
        scored = sorted(((f.id, dot(vec[0], self.vectors[f.id])) for f in found), key=lambda p: -p[1])
        return scored, found, seconds


def main():
    if kb_embed.model_path() is None:
        print("No model file: put", kb_embed.MODEL_NAME, "in", HERE / "data" / "models")
        return 1
    if not wait_ready():
        print("The embedding server did not answer; check the llama-server program and the model.")
        kb_embed.stop()
        return 1
    temp = Path(tempfile.mkdtemp(prefix="measure-meaning-"))
    kb_store.PATH = temp / "memory.db"                   # never data\memory.db
    try:
        meaning = Meaning()
        meaning.load(json.loads(CASE_FILES[0].read_text(encoding="utf-8")))
        for path in CASE_FILES:
            cases = json.loads(path.read_text(encoding="utf-8"))
            print(f"\n== {path.name}")
            report_questions(cases, meaning)
            report_unanswerable(cases, meaning)
        return 0
    finally:
        kb_embed.stop()
        shutil.rmtree(temp, ignore_errors=True)


def report_questions(cases, meaning):
    right_word, right_both, totals = {}, {}, {}
    seconds = []
    accepted = {t: {"right": 0, "wrong": 0} for t in THRESHOLDS}
    for q in cases["questions"]:
        lang, want = q["lang"], meaning.ids[q["fact"]]
        totals[lang] = totals.get(lang, 0) + 1
        word = kb_store.search(q["text"], limit=10)
        scored, found, elapsed = meaning.matches(q["text"])
        seconds.append(elapsed)
        if want in [f.id for f in word[:5]]:
            right_word[lang] = right_word.get(lang, 0) + 1
        both = kb_search._fuse(word, found)
        if want in [f.id for f in both[:5]]:
            right_both[lang] = right_both.get(lang, 0) + 1
        if scored:
            top_id, top_sim = scored[0]
            for t in THRESHOLDS:
                if top_sim >= t:
                    accepted[t]["right" if top_id == want else "wrong"] += 1
    for lang in sorted(totals):
        print(f"{lang:9} right fact in top 5: word {pct(right_word, totals, lang)}, "
              f"word+meaning {pct(right_both, totals, lang)}  ({totals[lang]} questions)")
    print("threshold (top meaning match only): right fact kept / wrong fact kept")
    for t in THRESHOLDS:
        print(f"  {t:.2f}: {accepted[t]['right']} / {accepted[t]['wrong']}")
    if seconds:
        print(f"time per query (embed + search): median {statistics.median(seconds) * 1000:.0f} ms, "
              f"worst {max(seconds) * 1000:.0f} ms")


def report_unanswerable(cases, meaning):
    rows = cases.get("unanswerable") or []
    if not rows:
        return
    tops = []
    for row in rows:
        scored, _, _ = meaning.matches(row["text"])
        tops.append(scored[0][1] if scored else -1.0)
    print("unanswerable questions, best meaning match still kept at threshold:")
    for t in THRESHOLDS:
        print(f"  {t:.2f}: {sum(1 for s in tops if s >= t)} of {len(rows)}")


def pct(hits, totals, lang):
    return f"{round(100 * hits.get(lang, 0) / totals[lang])}%"


if __name__ == "__main__":
    raise SystemExit(main())
