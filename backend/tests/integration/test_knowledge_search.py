"""Hybrid search, audience filtering, re-ranking and portal suggestions.

The deterministic test embedder (bag of words) stands in for the model, so these tests check the
search plumbing (both retrieval paths, fusion, filters, thresholds, isolation, tracking), not
answer quality. Answer quality is measured by the retrieval eval with the real models.
"""

from __future__ import annotations

import uuid

from sqlalchemy import text

from supportai.knowledge.embeddings import HashingEmbedder
from supportai.knowledge.search import SearchOptions, search
from supportai.worker.context import resources

from .conftest import Session, new_client, register
from .test_knowledge import add_article, add_faq
from .test_orgs import invite_and_accept
from .test_portal import signup, slug_of

API = "/api/v1/knowledge"


async def find(s: Session, query: str, **body) -> dict:
    res = await s.client.post(f"{API}/search", headers=s.headers, json={"query": query, **body})
    assert res.status_code == 200, res.text
    return res.json()


async def seed(owner: Session) -> dict[str, str]:
    refund = await add_faq(
        owner, "Can I get a refund?", "Yes, refunds are possible within 30 days."
    )
    shipping = await add_article(
        owner,
        "Shipping",
        "Orders ship from Rotterdam.\n\n## Delivery times\n\nDelivery takes 3 to 5 business days.",
    )
    internal = await add_faq(
        owner,
        "Refund approval limits",
        "Agents may approve refunds up to 200 EUR without a manager.",
        visibility="INTERNAL",
    )
    error_code = await add_faq(
        owner, "What does error ERR-4031 mean?", "ERR-4031 means the card was declined."
    )
    return {
        "refund": refund["id"],
        "shipping": shipping["id"],
        "internal": internal["id"],
        "error": error_code["id"],
    }


async def test_hybrid_search_finds_and_explains_matches(client):
    owner = await register(client, "owner@acme.example.com")
    ids = await seed(owner)

    result = await find(owner, "refunds within 30 days")
    top = result["hits"][0]
    assert top["source_id"] == ids["refund"]
    assert top["vector_rank"] == 1 and top["keyword_rank"] is not None
    assert top["fused_score"] > 0 and 0 < top["similarity"] <= 1
    assert top["source_title"] == "Can I get a refund?" and top["source_type"] == "FAQ"
    assert result["reranked"] is False and result["rerank_model"] is None  # off in tests
    assert set(result["timings_ms"]) == {"embed", "vector", "keyword", "fetch", "rerank"}

    # Staff see internal content; the customer audience never does.
    staff = await find(owner, "refund approval limits for agents")
    assert ids["internal"] in {h["source_id"] for h in staff["hits"]}
    public = await find(owner, "refund approval limits for agents", include_internal=False)
    assert ids["internal"] not in {h["source_id"] for h in public["hits"]}

    # Keyword search matches exact codes, and plural forms ("days" for "day").
    codes = await find(owner, "ERR-4031", mode="keyword")
    assert [h["source_id"] for h in codes["hits"]][:1] == [ids["error"]]
    assert codes["hits"][0]["vector_rank"] is None
    stems = await find(owner, "how many business day does delivery take", mode="keyword", limit=1)
    assert stems["hits"][0]["heading_path"] == "Shipping > Delivery times"

    # Unrelated questions return nothing rather than the least-bad chunk.
    assert (await find(owner, "office dog name"))["hits"] == []


async def test_reranker_reorders_and_filters(client):
    owner = await register(client, "owner@acme.example.com")
    ids = await seed(owner)

    class PrefersShipping:
        model_name = "test-reranker"

        async def score(self, query: str, documents: list[str]) -> list[float]:
            return [5.0 if "Delivery" in d else -20.0 for d in documents]

    async with resources().db.sessionmaker() as db:
        from supportai.core.db import set_context

        await set_context(db, org_id=uuid.UUID(owner.org_id))
        result = await search(
            db,
            uuid.UUID(owner.org_id),
            "refund delivery",
            embedder=HashingEmbedder(),
            reranker=PrefersShipping(),
            options=SearchOptions(min_rerank_score=-9.0),
        )
    assert result.reranked
    assert [h.source_id for h in result.hits] == [uuid.UUID(ids["shipping"])]
    assert result.hits[0].rerank_score == 5.0 and result.candidates > 1


async def test_search_respects_permissions_deletion_and_workspaces(client, app):
    owner = await register(client, "owner@acme.example.com")
    ids = await seed(owner)
    agent = await invite_and_accept(owner, app, "agent@acme.example.com")
    assert (await find(agent, "refunds within 30 days"))["hits"]

    await client.delete(f"{API}/sources/{ids['refund']}", headers=owner.headers)
    remaining = (await find(owner, "refunds within 30 days"))["hits"]
    assert ids["refund"] not in {h["source_id"] for h in remaining}

    other = await register(new_client(app), "owner@globex.example.com", org="Globex")
    assert (await find(other, "refunds within 30 days"))["hits"] == []

    res = await client.post(f"{API}/search", headers=owner.headers, json={"query": "x"})
    assert res.status_code == 422  # too short


# ---------------------------------------------------------------- portal suggestions


async def test_portal_suggestions_and_outcomes(client, app, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    ids = await seed(owner)
    await add_faq(owner, "How long do refunds take?", "Refunds reach your card in 5 days.")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    session = str(uuid.uuid4())

    res = await maria.client.post(
        maria.url("/suggestions"),
        headers=maria.headers,
        json={"query": "I want a refund", "session_key": session},
    )
    assert res.status_code == 200, res.text
    suggestions = res.json()
    assert suggestions and len(suggestions) <= 3
    shown = [s["source_id"] for s in suggestions]
    assert ids["internal"] not in shown and len(shown) == len(set(shown))  # one per source
    assert set(suggestions[0]) == {"source_id", "title", "type", "url", "heading_path", "excerpt"}

    # Nothing relevant: nothing shown, nothing recorded.
    other_session = str(uuid.uuid4())
    res = await maria.client.post(
        maria.url("/suggestions"),
        headers=maria.headers,
        json={"query": "office dog name", "session_key": other_session},
    )
    assert res.json() == []

    # A second search in the same session merges what was shown.
    await maria.client.post(
        maria.url("/suggestions"),
        headers=maria.headers,
        json={"query": "delivery times", "session_key": session},
    )
    async with owner_engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT session_key::text, outcome::text, cardinality(source_ids) "
                    "FROM knowledge_suggestion_sessions"
                )
            )
        ).all()
    assert [(r[0], r[1]) for r in rows] == [(session, "SHOWN")]
    assert rows[0][2] > len(shown)

    # Another customer cannot touch this session.
    john = await signup(app, slug_of(owner), "john@customer.example.com", name="John")
    res = await john.client.post(
        maria.url(f"/suggestions/{session}/resolved"), headers=john.headers
    )
    assert res.status_code == 404

    res = await maria.client.post(
        maria.url(f"/suggestions/{session}/resolved"), headers=maria.headers
    )
    assert res.status_code == 204
    insights = (await client.get(f"{API}/insights", headers=owner.headers)).json()
    assert insights == {"days": 30, "sessions": 1, "resolved": 1, "tickets": 0, "abandoned": 0}

    # A second request where the customer sent it anyway.
    session_two = str(uuid.uuid4())
    await maria.client.post(
        maria.url("/suggestions"),
        headers=maria.headers,
        json={"query": "can I get a refund", "session_key": session_two},
    )
    created = await maria.client.post(
        maria.url("/tickets"),
        headers=maria.headers,
        json={
            "subject": "Refund for order 1001",
            "body": "Please refund my order.",
            "suggestion_session": session_two,
        },
    )
    assert created.status_code == 201, created.text
    insights = (await client.get(f"{API}/insights", headers=owner.headers)).json()
    assert insights == {"days": 30, "sessions": 2, "resolved": 1, "tickets": 1, "abandoned": 0}

    # Staff tokens are not portal tokens.
    res = await client.post(
        maria.url("/suggestions"),
        headers=owner.headers,
        json={"query": "refund", "session_key": session},
    )
    assert res.status_code == 401
