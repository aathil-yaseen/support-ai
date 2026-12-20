"""Retrieval evaluation with the real models (run with: pytest -m eval -s).

Loads the eval corpus (backend/eval/corpus) through the normal API and ingestion, embeds it with
the configured embedding model, and asks the labelled questions (backend/eval/questions.jsonl)
under four setups: vector only, keyword only, hybrid (fused), and hybrid + re-ranking.

Ranking metrics ignore the score thresholds; "answered" metrics apply them, as the product does.
The product uses "hybrid"; "hybrid + rerank" is measured to show why re-ranking is off by default.
Writes backend/eval/results.json and backend/eval/RESULTS.md, and fails if the configured setup
drops below the quality gate. The corpus and questions are small and synthetic: this is a
regression check, not a claim about quality on any particular real knowledge base.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, replace

import pytest

from supportai.core.config import Settings, get_settings
from supportai.core.db import set_context
from supportai.knowledge.embeddings import FastEmbedder, FastReranker
from supportai.knowledge.search import SearchOptions, search
from supportai.worker.context import resources

from .eval_corpus import EVAL_DIR, load_corpus

pytestmark = pytest.mark.eval

EMBED_MODEL = "BAAI/bge-small-en-v1.5"
RERANK_MODEL = "Xenova/ms-marco-MiniLM-L-6-v2"

# The product's default thresholds (core/config.py field defaults, not the test environment's).
MIN_SIMILARITY = Settings.model_fields["search_min_similarity"].default
MIN_RERANK_SCORE = Settings.model_fields["search_min_rerank_score"].default

# Quality gate for the setup the product uses (hybrid, no re-ranking). Set a little below the
# measured values so normal variation passes and real regressions fail.
GATED_SETUP = "hybrid"
GATE = {"hit_at_1": 0.85, "hit_at_5": 0.95, "mrr": 0.88, "no_answer_accuracy": 0.75}


@dataclass
class Question:
    q: str
    source: str | None
    section: str | None
    audience: str


def load_questions() -> list[Question]:
    out = []
    for line in (EVAL_DIR / "questions.jsonl").read_text(encoding="utf-8").splitlines():
        if line.strip():
            d = json.loads(line)
            out.append(
                Question(d["q"], d.get("source"), d.get("section"), d.get("audience", "customer"))
            )
    return out


SETUPS = {
    "vector": {"mode": "vector", "rerank": False},
    "keyword": {"mode": "keyword", "rerank": False},
    "hybrid": {"mode": "hybrid", "rerank": False},
    "hybrid + rerank": {"mode": "hybrid", "rerank": True},
}


async def test_retrieval_quality(client, owner_engine):
    settings = get_settings()
    cache = settings.embedding_cache_dir
    embedder = FastEmbedder(EMBED_MODEL, cache)
    reranker = FastReranker(RERANK_MODEL, cache)

    # 1. Load the corpus through the API, then index it with the real model.
    owner, keys = await load_corpus(client, owner_engine, embedder)
    org_id = uuid.UUID(owner.org_id)

    # 3. Ask every question under every setup.
    questions = load_questions()
    answerable = [q for q in questions if q.source]
    unanswerable = [q for q in questions if not q.source]
    n = len(answerable)
    report: dict[str, dict] = {}
    details: list[dict] = []
    async with resources().db.sessionmaker() as db:
        await set_context(db, org_id=org_id)
        for name, setup in SETUPS.items():
            hits1 = hits5 = rr = sections = answered = 0
            no_answer_ok = 0
            latency = []
            for question in questions:
                base = SearchOptions(
                    limit=10,
                    mode=setup["mode"],
                    rerank=setup["rerank"],
                    include_internal=question.audience == "staff",
                    min_similarity=MIN_SIMILARITY,
                    min_rerank_score=MIN_RERANK_SCORE,
                )
                ranked = await search(
                    db,
                    org_id,
                    question.q,
                    embedder=embedder,
                    reranker=reranker if setup["rerank"] else None,
                    options=replace(base, apply_threshold=False),
                )
                kept = await search(
                    db,
                    org_id,
                    question.q,
                    embedder=embedder,
                    reranker=reranker if setup["rerank"] else None,
                    options=base,
                )
                latency.append(sum(ranked.timings_ms.values()))
                order = [keys[h.source_id] for h in ranked.hits]
                top = ranked.hits[0] if ranked.hits else None
                if question.source:
                    if order[:1] == [question.source]:
                        hits1 += 1
                    if question.source in order[:5]:
                        hits5 += 1
                    if question.source in order:
                        rr += 1 / (order.index(question.source) + 1)
                    if question.section and any(
                        keys[h.source_id] == question.source
                        and question.section.lower() in (h.heading_path + h.content).lower()
                        for h in ranked.hits[:3]
                    ):
                        sections += 1
                    if kept.hits and keys[kept.hits[0].source_id] == question.source:
                        answered += 1
                elif not kept.hits:
                    no_answer_ok += 1
                details.append(
                    {
                        "setup": name,
                        "question": question.q,
                        "audience": question.audience,
                        "expected": question.source,
                        "top": keys[top.source_id] if top else None,
                        "top_similarity": top.similarity if top else None,
                        "top_rerank": top.rerank_score if top else None,
                        "kept": len(kept.hits),
                    }
                )
            report[name] = {
                "hit_at_1": round(hits1 / n, 3),
                "hit_at_5": round(hits5 / n, 3),
                "mrr": round(rr / n, 3),
                "section_at_3": round(sections / n, 3),
                "answered_correctly": round(answered / n, 3),
                "no_answer_accuracy": round(no_answer_ok / len(unanswerable), 3),
                "median_ms": sorted(latency)[len(latency) // 2],
            }

    # 4. Write the results.
    summary = {
        "embedding_model": EMBED_MODEL,
        "rerank_model": RERANK_MODEL,
        "thresholds": {"min_similarity": MIN_SIMILARITY, "min_rerank_score": MIN_RERANK_SCORE},
        "questions": {"answerable": n, "unanswerable": len(unanswerable)},
        "setups": report,
    }
    (EVAL_DIR / "results.json").write_text(
        json.dumps({**summary, "details": details}, indent=2) + "\n", encoding="utf-8"
    )
    rows = [
        "| Setup | Hit@1 | Hit@5 | MRR | Right section in top 3 | Answered correctly | "
        "No-answer accuracy | Median latency |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, m in report.items():
        rows.append(
            f"| {name} | {m['hit_at_1']:.0%} | {m['hit_at_5']:.0%} | {m['mrr']:.2f} | "
            f"{m['section_at_3']:.0%} | {m['answered_correctly']:.0%} | "
            f"{m['no_answer_accuracy']:.0%} | {m['median_ms']:.0f} ms |"
        )
    (EVAL_DIR / "RESULTS.md").write_text(
        "# Retrieval eval results\n\n"
        f"Generated by `pytest -m eval`. {n} answerable and {len(unanswerable)} unanswerable "
        f"questions over the Tallowbook sample corpus. Embeddings: `{EMBED_MODEL}`; "
        f"re-ranker: `{RERANK_MODEL}`. Thresholds: similarity >= {MIN_SIMILARITY} (without "
        f"re-ranking), re-rank score >= {MIN_RERANK_SCORE} (with re-ranking).\n\n"
        + "\n".join(rows)
        + '\n\nHit@k and MRR are by source and ignore thresholds. "Answered correctly" and '
        '"No-answer accuracy" apply them, as the product does. Latency is measured on the '
        "machine that ran the eval, models on CPU.\n",
        encoding="utf-8",
    )
    print("\n" + "\n".join(rows))

    # 5. Quality gate.
    gated = report[GATED_SETUP]
    for metric, minimum in GATE.items():
        assert gated[metric] >= minimum, f"{metric} {gated[metric]} < {minimum}"
