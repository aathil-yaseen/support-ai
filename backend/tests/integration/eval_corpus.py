"""The eval corpus (backend/eval/corpus), loaded through the API and indexed with a real model."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from sqlalchemy import text

from supportai.core.config import get_settings
from supportai.knowledge.embeddings import Embedder
from supportai.knowledge.ingest import ingest_source
from supportai.worker.context import resources

from .conftest import Session, register
from .test_knowledge import add_faq, upload

EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"


async def load_corpus(
    client, owner_engine, embedder: Embedder
) -> tuple[Session, dict[uuid.UUID, str]]:
    """Create the Tallowbook workspace with every corpus document; returns it and source keys."""
    owner = await register(client, "eval@tallowbook.example.com", org="Tallowbook")
    keys: dict[uuid.UUID, str] = {}
    for path in sorted((EVAL_DIR / "corpus").glob("*.md")):
        res = await upload(owner, path.name, path.read_bytes())
        assert res.status_code == 201, res.text
        keys[uuid.UUID(res.json()["id"])] = path.name
    for faq in json.loads((EVAL_DIR / "corpus" / "faqs.json").read_text(encoding="utf-8")):
        source = await add_faq(owner, faq["question"], faq["answer"], faq["visibility"])
        keys[uuid.UUID(source["id"])] = f"faq:{faq['question']}"

    # Re-index every source with the given model (the model change forces new embeddings).
    org_id = uuid.UUID(owner.org_id)
    async with owner_engine.connect() as conn:
        revisions = dict(
            (await conn.execute(text("SELECT id, revision FROM knowledge_sources"))).all()
        )
    for source_id in keys:
        status = await ingest_source(
            org_id,
            source_id,
            revisions[source_id],
            res=resources(),
            settings=get_settings(),
            embedder=embedder,
        )
        assert status is not None and status.value == "READY"
    return owner, keys
