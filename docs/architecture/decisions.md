# Architecture Decision Records

Short records of the decisions that shape SupportAI v2. Each states the context, the decision,
and what was given up. Status values: Proposed · Accepted · Superseded.

---

## ADR-001: One Python/FastAPI backend replaces NestJS + separate AI service

**Status:** Accepted (2026-12-14)

**Context.** v1 ran a NestJS API and a Python FastAPI "AI service" that the API called over
unauthenticated HTTP at a hard-coded address. Auth, validation and error handling existed only
in NestJS. The project goal is to demonstrate Python backend and AI engineering.

**Decision.** A single FastAPI codebase organized as a modular monolith, deployed as two
process types (API, worker) from one image.

**Consequences.** + One auth model, one deployment unit, no internal network hop, the AI code
lives next to the data it needs. − The NestJS code is not reused (domain rules are carried
over). − If the AI part ever needs independent scaling (e.g. GPU inference), it would be split
out again. That is not needed while inference is an external API plus small CPU models.

---

## ADR-002: PostgreSQL + pgvector + full-text search, no separate vector database

**Status:** Accepted

**Context.** The KB will hold thousands to low millions of chunks per deployment. Retrieval must
filter by org and visibility, and stay consistent with document updates and deletes.

**Decision.** Store embeddings in pgvector (HNSW) next to the relational data and use built-in
`tsvector` for keyword search. Fuse the two with RRF.

**Consequences.** + Transactional consistency (delete a document = its chunks are gone), RLS
applies to vectors too, one backup, one system to operate. + Hybrid search without another
service. − At very large scale (hundreds of millions of vectors) a dedicated engine may be
faster. FAISS was rejected: it is a library with no persistence, filtering or multi-tenancy of
its own.

---

## ADR-003: No LangChain / LlamaIndex

**Status:** Accepted

**Context.** The pipeline is retrieve → rerank → generate with citations, plus a small tool loop.

**Decision.** Use the official `anthropic` SDK directly with a thin in-house gateway (~300 lines)
for prompts, tracing, budgets and fallbacks.

**Consequences.** + Every step is explicit, testable and explainable. Fewer dependencies and
less API churn. Direct access to provider features (native citations, structured outputs,
prompt caching, server-side fallbacks) without waiting for framework support. − We write our own
small abstractions. If a second LLM provider becomes a hard requirement, the gateway gets a
second implementation of its provider interface.

---

## ADR-004: Claude models per feature, configurable (superseded by ADR-011)

**Status:** Accepted

**Decision.** `claude-haiku-5-5` for triage, summaries and query condensation; `claude-sonnet-5-5`
for reply drafts and the chatbot; `claude-opus-5-5` as eval judge. All set by environment
variables and compared using the eval suite. Sonnet/Opus calls enable server-side refusal
fallback; API failures fall back per feature (see AI pipeline §9).

**Consequences.** + Cost scales with volume sensibly (high-volume structured work on the cheapest
model). − Two production models to evaluate. The eval suite is what keeps this honest.

**Amended (M4 pass one).** Until the AI eval exists there is no measurement to justify a cheaper
model, so every feature defaults to `claude-opus-5-5`. Switching triage or summaries to
`claude-haiku-5-5` is a one-line environment change, to be made once the eval shows quality
holds.

---

## ADR-005: Local embeddings and reranker via fastembed (ONNX)

**Status:** Proposed. Final model chosen by the retrieval eval in Phase 5.

**Decision.** Default `BAAI/bge-small-en-v1.5` (384-d) and a small cross-encoder reranker,
run with fastembed (ONNX Runtime, no PyTorch).

**Consequences.** + No per-call cost, no data leaves the system for embedding, small Docker
images. − CPU inference adds tens of milliseconds per query. Multilingual quality depends on the
chosen model, so a multilingual candidate is part of the benchmark.

---

## ADR-006: Customer chatbot is a self-hosted tool loop on the Messages API

**Status:** Accepted

**Context.** The chatbot needs ~5 tools that query our database under the session's tenant and
customer identity, per-turn guardrails, SSE streaming to the widget, and our own logging.
Anthropic also offers Managed Agents (hosted loop + sandbox), which suits long-running agents
that need a file system or code execution.

**Decision.** Implement the loop ourselves on the Messages API with strict tools, `tool_choice:
auto`, an iteration cap, and history replayed unchanged.

**Consequences.** + Tools run inside our process with RLS and authorization; low latency; no
session runtime cost; full control over streaming and logging. − We own the loop code
(small and well tested).

---

## ADR-007: Taskiq + Redis for background jobs

**Status:** Accepted

**Decision.** Taskiq (async-native, actively maintained) with the Redis broker. arq was rejected
because it is in maintenance-only mode. Celery was rejected as heavier, with weaker asyncio
integration.

**Consequences.** + Same async code style as the API. − Taskiq's delivery is at-least-once
only when configured with acknowledgements; tasks are therefore written to be idempotent.

---

## ADR-008: Multi-tenant from day one with RLS

**Status:** Accepted

**Decision.** Organizations are the tenant boundary. Every tenant table has `org_id`, the app
filters explicitly, and PostgreSQL RLS policies enforce isolation as a second layer using a
per-transaction `app.org_id` setting and a non-owner database role.

**Consequences.** + A forgotten filter returns nothing instead of leaking data; isolation is
testable. − Slightly more setup (two DB roles, `SECURITY DEFINER` functions for pre-auth
lookups). Every job must set the org context explicitly.

---

## ADR-009: Tokens: short-lived JWT in memory + rotating refresh token in httpOnly cookie

**Status:** Accepted

**Decision.** See [06-security.md §2](06-security.md#2-authentication). The web app proxies
`/api` so the cookie is same-origin with `SameSite=Strict`.

**Consequences.** + XSS cannot read a long-lived credential; sessions are revocable; stolen
refresh tokens are detected on reuse. − Requires a refresh round-trip on page load.

---

## ADR-010: Next.js app proxies the API; widget is an iframe

**Status:** Accepted

**Decision.** The web app rewrites `/api/*` to the backend. The widget is a tiny loader script
plus an iframe served by the web app.

**Consequences.** + Same-origin cookies, no CORS complexity for the main app; the widget is
isolated from host-page CSS/JS and restricted by `frame-ancestors`. − The web tier sits in the
API request path, so it must be deployed close to the API.

---

## ADR-011: OpenAI instead of Claude as the model provider

**Status:** Accepted (December 2026). Supersedes the provider choice in ADR-003 and ADR-004.

**Context.** The project owner plans to get an OpenAI API key, not an Anthropic one, so AI
features would otherwise stay off. One provider keeps the gateway small (ADR-003).

**Decision.** The gateway calls the OpenAI Responses API through the official `openai` Python
SDK: structured outputs (`responses.parse` with a Pydantic `text_format`), function calling for
the chat tools, `reasoning.effort` per feature, and `store=False`, so OpenAI keeps no copy of
the conversation. Every feature defaults to `gpt-6.2-sol`; each model stays an environment
variable (`gpt-6-luna` is the cheap option for triage). Claude's native citations have no
equivalent for our own passages, so drafts and chat answers are structured outputs split into
segments that each list the passages they rely on (passage numbers for drafts, `kb://` ids for
chat); ids that were never sent are dropped.

**Consequences.** + AI works with the key the owner can get; nothing is stored at OpenAI.
− Citations are asked for in the output schema and checked, not enforced by the API, so a cited
passage may not support its sentence as tightly; the AI eval measures this. − No server-side
fallback when a request is refused: a refusal is recorded and shown as an error.
