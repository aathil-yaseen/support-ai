"""AI features: triage, summaries, similar tickets and cited reply drafts.

Claude is replaced by a scripted stand-in that returns real SDK response types, so the code
that reads responses (stop reasons, structured output, citations, usage) runs unchanged.
The real API is never called in tests.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import text

from supportai.ai import gateway
from supportai.ai.schemas import TriageOutput
from supportai.core.config import get_settings

from .claude_stub import message, parsed
from .conftest import Session, register
from .test_knowledge_search import add_faq
from .test_portal import signup, slug_of

API = "/api/v1"


def triage_output(**overrides: Any) -> TriageOutput:
    values: dict[str, Any] = {
        "priority": "HIGH",
        "sentiment": "NEGATIVE",
        "intent": "Login Problem",
        "language": "en",
        "summary": "Customer cannot log in after resetting the password twice.",
        "urgency_signals": [],
        "suggested_tags": ["login", "Password"],
        "confidence": "high",
    }
    return TriageOutput(**(values | overrides))


async def staff_ticket(owner: Session, subject: str, body: str) -> dict:
    res = await owner.client.post(
        f"{API}/tickets",
        headers=owner.headers,
        json={
            "customer": {"email": "jane@customer.example.com", "name": "Jane Customer"},
            "subject": subject,
            "body": body,
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


async def runs(owner_engine) -> list[dict]:
    async with owner_engine.connect() as conn:
        rows = await conn.execute(
            text("SELECT feature, status, model, input_tokens, cost_usd, error_code FROM ai_runs")
        )
        return [dict(r._mapping) for r in rows]


# ------------------------------------------------------------------------------ no AI key


async def test_without_api_key_ai_is_off_but_similar_tickets_work(client, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    first = await staff_ticket(
        owner, "Cannot log in", "I reset my password and still cannot log in."
    )
    second = await staff_ticket(owner, "Login fails", "I cannot log in after a password reset.")
    await staff_ticket(owner, "Invoice address", "Please change the address on my invoices.")
    url = f"{API}/tickets/{second['id']}/ai"

    ai = (await client.get(url, headers=owner.headers)).json()
    assert ai == {"configured": False, "triage": None, "triaged_at": None, "summary": None}

    similar = (await client.get(f"{url}/similar", headers=owner.headers)).json()
    assert [s["number"] for s in similar] == [first["number"]]
    assert similar[0]["same_customer"] is True

    for path in ("/draft", "/summary"):
        res = await client.post(f"{url}{path}", headers=owner.headers, json={})
        assert res.status_code == 503 and res.json()["code"] == "ai.not_configured"
    assert await runs(owner_engine) == []


# ---------------------------------------------------------------------------------- triage


async def test_portal_ticket_is_triaged_and_priority_applied(client, app, claude, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    claude.replies.append(parsed(triage_output(urgency_signals=["security", "security"])))

    res = await maria.client.post(
        maria.url("/tickets"),
        headers=maria.headers,
        json={"subject": "Someone logged in to my account", "body": "I see logins from abroad."},
    )
    assert res.status_code == 201, res.text
    number = res.json()["number"]
    ticket = (await client.get(f"{API}/tickets/by-number/{number}", headers=owner.headers)).json()

    # The request sent to Claude: structured output, low effort, refusal fallback.
    request = claude.requests[0]
    assert request["output_format"] is TriageOutput
    assert request["output_config"] == {"effort": "low"}
    assert request["fallbacks"] == "default" and request["betas"] == [gateway.FALLBACK_BETA]
    assert "logins from abroad" in request["messages"][0]["content"]

    ai = (await client.get(f"{API}/tickets/{ticket['id']}/ai", headers=owner.headers)).json()
    triage = ai["triage"]
    assert triage["intent"] == "login_problem"
    assert triage["urgency_signals"] == ["security"]
    assert triage["suggested_tags"] == ["login", "password"]
    assert triage["applied"] == {"priority": "HIGH"}
    assert ticket["priority"] == "HIGH"

    events = (
        await client.get(f"{API}/tickets/{ticket['id']}/events", headers=owner.headers)
    ).json()
    change = next(e for e in events if e["type"] == "priority_changed")
    assert change["actor_type"] == "AI" and change["data"]["reason"] == "ai_triage"

    [run] = await runs(owner_engine)
    assert run["feature"] == "TRIAGE" and run["status"] == "SUCCESS"
    assert run["input_tokens"] == 1200 and float(run["cost_usd"]) == pytest.approx(0.0108)


async def test_triage_never_overrides_people(client, claude):
    owner = await register(client, "owner@acme.example.com")
    claude.replies.append(parsed(triage_output(priority="CRITICAL")))
    # An agent opened it: the priority they chose stays.
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")
    assert ticket["priority"] == "MEDIUM"
    ai = (await client.get(f"{API}/tickets/{ticket['id']}/ai", headers=owner.headers)).json()
    assert ai["triage"]["priority"] == "CRITICAL" and ai["triage"]["applied"] == {}


async def test_refusal_and_api_errors_are_recorded_not_applied(client, app, claude, owner_engine):
    import anthropic
    import httpx2

    owner = await register(client, "owner@acme.example.com")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    claude.replies.append(
        message(
            [],
            stop_reason="refusal",
            stop_details={"type": "refusal", "category": "cyber", "explanation": None},
        )
    )
    res = await maria.client.post(
        maria.url("/tickets"), headers=maria.headers, json={"subject": "Help", "body": "..."}
    )
    assert res.status_code == 201  # the ticket is created whatever the AI does
    ticket_id = res.json()["id"]

    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    claude.replies.append(
        anthropic.InternalServerError(
            "overloaded", response=httpx2.Response(529, request=request), body=None
        )
    )
    res = await client.post(f"{API}/tickets/{ticket_id}/ai/triage", headers=owner.headers)
    assert res.status_code == 502 and res.json()["code"] == "ai.error"

    ai = (await client.get(f"{API}/tickets/{ticket_id}/ai", headers=owner.headers)).json()
    assert ai["triage"] is None
    statuses = sorted((r["status"], r["error_code"]) for r in await runs(owner_engine))
    assert statuses == [("ERROR", "http_529"), ("REFUSAL", "refusal:cyber")]


async def test_daily_budget_stops_ai_calls(client, claude, monkeypatch):
    owner = await register(client, "owner@acme.example.com")
    monkeypatch.setattr(get_settings(), "ai_daily_token_budget", 1000)
    claude.replies.append(parsed(triage_output()))
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")  # uses 1500 tokens
    res = await client.post(f"{API}/tickets/{ticket['id']}/ai/summary", headers=owner.headers)
    assert res.status_code == 429 and res.json()["code"] == "ai.budget_exceeded"


# --------------------------------------------------------------------------------- summary


async def test_summary_is_stored_and_marked_outdated(client, claude):
    owner = await register(client, "owner@acme.example.com")
    claude.replies.append(parsed(triage_output()))
    ticket = await staff_ticket(owner, "Cannot log in", "I reset my password twice.")
    await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "Checked the auth logs: account locked.", "visibility": "INTERNAL"},
    )
    claude.replies.append(message([{"type": "text", "text": "Jane cannot log in. Locked."}]))
    url = f"{API}/tickets/{ticket['id']}/ai"

    res = await client.post(f"{url}/summary", headers=owner.headers)
    assert res.status_code == 200, res.text
    assert res.json()["text"] == "Jane cannot log in. Locked."
    sent = claude.requests[-1]["messages"][0]["content"]
    assert "[Internal note (staff only)" in sent and "I reset my password twice." in sent

    await client.post(
        f"{API}/tickets/{ticket['id']}/messages",
        headers=owner.headers,
        json={"body": "I unlocked the account."},
    )
    summary = (await client.get(url, headers=owner.headers)).json()["summary"]
    assert summary["text"] == "Jane cannot log in. Locked." and summary["outdated"] is True


# ----------------------------------------------------------------------------------- draft


async def test_draft_cites_knowledge_passages(client, claude, owner_engine):
    owner = await register(client, "owner@acme.example.com")
    await add_faq(owner, "Can I get a refund?", "Yes, refunds are possible within 30 days.")
    await add_faq(
        owner,
        "Can I get a refund approved without a manager?",
        "Agents may approve a refund up to 200 EUR without a manager.",
        visibility="INTERNAL",
    )
    claude.replies.append(parsed(triage_output()))
    ticket = await staff_ticket(owner, "Refund", "Can I get a refund for my order from last week?")
    url = f"{API}/tickets/{ticket['id']}/ai/draft"

    def answer(kwargs: dict[str, Any]) -> Any:
        content = kwargs["messages"][0]["content"]
        results = [b for b in content if b["type"] == "search_result"]
        refund = next(i for i, b in enumerate(results) if b["title"] == "Can I get a refund?")
        assert all(b["citations"] == {"enabled": True} for b in results)
        assert any("internal: for the agent" in b["title"] for b in results)
        assert "shorter please" in content[-1]["text"]
        return message(
            [
                {"type": "text", "text": "Hi Jane,\n\n"},
                {
                    "type": "text",
                    "text": "Yes, you can get a refund within 30 days.",
                    "citations": [
                        {
                            "type": "search_result_location",
                            "cited_text": results[refund]["content"][0]["text"],
                            "source": results[refund]["source"],
                            "title": results[refund]["title"],
                            "search_result_index": refund,
                            "start_block_index": 0,
                            "end_block_index": 1,
                        }
                    ],
                },
                {"type": "text", "text": " [Agent: confirm the order date]"},
            ]
        )

    claude.replies.append(answer)

    res = await client.post(url, headers=owner.headers, json={"instruction": "shorter please"})
    assert res.status_code == 200, res.text
    draft = res.json()
    assert draft["text"].startswith("Hi Jane,") and "[Agent:" in draft["text"]
    assert draft["warnings"] == ["needs_input"]
    cited = next(s for s in draft["segments"] if s["sources"])
    source = next(s for s in draft["sources"] if s["index"] == cited["sources"][0])
    assert source["title"] == "Can I get a refund?" and source["visibility"] == "PUBLIC"
    assert claude.requests[-1]["output_config"] == {"effort": "medium"}

    draft_run = [r for r in await runs(owner_engine) if r["feature"] == "DRAFT"]
    assert len(draft_run) == 1 and draft_run[0]["status"] == "SUCCESS"


async def test_draft_without_matching_knowledge_warns(client, claude):
    owner = await register(client, "owner@acme.example.com")
    claude.replies.append(parsed(triage_output()))
    ticket = await staff_ticket(owner, "Office dog", "What is the name of your office dog?")
    claude.replies.append(message([{"type": "text", "text": "Hi, thanks for asking!"}]))
    res = await client.post(
        f"{API}/tickets/{ticket['id']}/ai/draft", headers=owner.headers, json={}
    )
    assert res.status_code == 200, res.text
    assert res.json()["warnings"] == ["no_sources"] and res.json()["sources"] == []
    content = claude.requests[-1]["messages"][0]["content"]
    assert [b["type"] for b in content] == ["text"]
    assert "No knowledge base passages matched" in content[0]["text"]


async def test_ai_routes_need_ticket_permissions(client, app):
    owner = await register(client, "owner@acme.example.com")
    ticket = await staff_ticket(owner, "Cannot log in", "Locked out.")
    maria = await signup(app, slug_of(owner), "maria@customer.example.com")
    # A customer's portal token is not a staff token.
    res = await maria.client.get(f"{API}/tickets/{ticket['id']}/ai", headers=maria.headers)
    assert res.status_code == 401
    other = await register(client, "other@globex.example.com")
    res = await client.get(f"{API}/tickets/{ticket['id']}/ai/similar", headers=other.headers)
    assert res.status_code == 404
