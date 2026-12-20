# 01 — System Architecture

Status: **Proposed (Phase 3)** · Branch: `v2` · Last updated: 2026-12-14

This document describes the target architecture for SupportAI v2. It replaces the v1 stack
(Next.js → NestJS/Prisma → separate unauthenticated FastAPI "AI service"). The reasoning behind
each major choice is recorded in [decisions.md](decisions.md).

---

## 1. Goals and non-goals

**Goals**

1. A multi-tenant support platform where an organization (workspace) runs a help desk:
   agents work tickets, customers use a portal or a website chat widget.
2. AI that measurably reduces work: automatic triage, grounded reply drafts, a customer
   chatbot that answers from the knowledge base and hands off to humans when unsure.
3. Production habits: tenant isolation, secure auth, background jobs, observability,
   evaluation, automated tests, CI, containerized deployment.
4. Everything that appears in the UI works end to end. No mock data in the product.

**Non-goals for v2**

- Voice/phone channels, social-media channels, a marketplace of integrations.
- Billing/subscriptions.
- Training or fine-tuning models.
- Microservices. v2 is one backend codebase deployed as two process types (API + worker).

---

## 2. System context

```mermaid
flowchart LR
  subgraph Clients
    A[Agent / Admin<br/>browser]
    C[Customer<br/>portal]
    W[Website visitor<br/>chat widget iframe]
  end

  subgraph SupportAI
    WEB[Next.js web app<br/>agent workspace, portal, widget]
    API[FastAPI API<br/>REST + WebSocket + SSE]
    WK[Worker<br/>Taskiq jobs + schedules]
    PG[(PostgreSQL 18<br/>+ pgvector + FTS)]
    RD[(Redis<br/>queue · pub/sub · rate limits)]
    FS[(File storage<br/>local disk / S3-compatible)]
  end

  LLM[OpenAI API]
  SMTP[SMTP provider<br/>Mailpit in dev]
  OTEL[OTel collector<br/>optional]

  A & C & W --> WEB
  WEB -- /api/* proxied --> API
  WEB -- WebSocket --> API
  API --> PG & RD & FS
  WK --> PG & RD & FS
  API -- enqueue --> RD
  RD -- jobs --> WK
  API & WK --> LLM
  WK --> SMTP
  API & WK -.traces.-> OTEL
```

| Component | Responsibility |
|---|---|
| **Web (Next.js 16)** | Agent workspace, admin settings, analytics, customer portal, and the widget's chat UI (served in an iframe). Proxies `/api/*` to the API so auth cookies stay same-origin. |
| **API (FastAPI)** | REST endpoints, auth, authorization, validation, WebSocket hub, SSE streaming for chat, synchronous AI calls that a user is waiting on (chat replies, reply drafts). |
| **Worker (Taskiq)** | Slow or retryable work: document ingestion and embedding, ticket triage, duplicate detection, SLA checks, email delivery, URL re-crawls, analytics rollups. Uses the same codebase and image as the API with a different entrypoint. |
| **PostgreSQL 18 + pgvector** | Single source of truth: relational data, vector embeddings (HNSW), and full-text search (`tsvector`). Row-level security for tenant isolation. |
| **Redis** | Taskiq broker and result backend, pub/sub to fan out WebSocket events across API replicas, rate-limit counters, short-lived caches. Redis holds nothing that cannot be rebuilt. |
| **File storage** | Ticket attachments and uploaded knowledge files. `LocalStorage` in development, `S3Storage` (any S3-compatible service) in production, behind one interface. |
| **OpenAI API** | LLM for triage, summaries, reply drafts and the chatbot (see ADR-011). Accessed only through the backend's `ai.llm` module. |

---

## 3. Backend: modular monolith

One Python package, `supportai`, organized by business module. Each module owns its models,
schemas, service logic and router. Modules call each other through service functions, never by
reaching into another module's tables directly.

```
backend/
├── pyproject.toml · uv.lock · Dockerfile · alembic.ini
├── alembic/                     # migrations (autogenerate + reviewed by hand)
├── src/supportai/
│   ├── main.py                  # app factory: middleware, routers, lifespan
│   ├── core/                    # config, db session, redis, security, errors,
│   │                            # pagination, rate limiting, logging, telemetry, tenancy
│   ├── auth/                    # login, refresh rotation, password reset, invitations
│   ├── orgs/                    # organizations, memberships, teams, settings
│   ├── customers/               # customer profiles + interaction history
│   ├── tickets/                 # tickets, messages, notes, attachments, events,
│   │                            # lifecycle state machine, routing, SLA, CSAT
│   ├── knowledge/               # sources, versions, chunks, parsers, ingestion pipeline
│   ├── conversations/           # chatbot conversations (portal + widget)
│   ├── ai/
│   │   ├── llm/                 # provider interface, Anthropic client, pricing, fallbacks
│   │   ├── prompts/             # versioned prompt files + registry
│   │   ├── retrieval/           # embedder, hybrid search, reranker
│   │   ├── features/            # triage, summarize, draft_reply, chat_agent, duplicates
│   │   ├── guardrails/          # input screening, output checks, PII redaction
│   │   └── tracing.py           # ai_runs recording + OTel spans
│   ├── notifications/           # in-app notifications, email, websocket publishing
│   ├── realtime/                # WebSocket endpoint, connection manager, Redis pub/sub
│   ├── analytics/               # metric queries, CSV export
│   ├── audit/                   # append-only audit log
│   ├── files/                   # storage interface, upload validation, downloads
│   └── worker/                  # Taskiq broker, task registry, schedules
├── tests/                       # unit · integration (real Postgres) · security · api
└── evals/                       # datasets (JSONL), runners, metrics, reports
```

**Layering inside a module**

```
router.py   → HTTP: parse/validate (Pydantic), auth dependencies, status codes
service.py  → business rules, transactions, permission checks, emits domain events
models.py   → SQLAlchemy ORM models
schemas.py  → Pydantic request/response models (separate customer-facing vs agent-facing)
tasks.py    → Taskiq tasks owned by the module (if any)
```

**Domain events.** Services emit events such as `ticket.created` or `message.created` through a
small in-process dispatcher. Handlers enqueue jobs (triage, notifications) and publish real-time
updates. Jobs are enqueued **after the database transaction commits** (outbox-lite: handlers run
on `after_commit`), so a worker never sees a ticket that was rolled back.

---

## 4. Key request flows

### 4.1 Customer creates a ticket (portal)

```mermaid
sequenceDiagram
  participant P as Portal
  participant API
  participant DB as Postgres
  participant Q as Redis/Taskiq
  participant WK as Worker
  participant LLM as Claude

  P->>API: POST /api/v1/portal/tickets
  API->>DB: insert ticket + first message + event (one transaction)
  API-->>P: 201 ticket (status OPEN)
  API->>Q: enqueue triage_ticket(ticket_id) after commit
  Q->>WK: triage_ticket
  WK->>DB: load ticket, org categories, SLA policies
  WK->>LLM: structured triage (category, priority, sentiment, intent, language, summary)
  WK->>DB: apply triage, compute SLA due dates, route to agent, find duplicates, record ai_run
  WK->>Q: publish ticket.updated + notification
  Q-->>API: pub/sub
  API-->>Agent: WebSocket ticket.assigned
```

If the LLM is unavailable or not configured, triage is skipped: the ticket keeps default
priority, SLA uses the default policy, routing uses the fallback rule, and the ticket shows
"AI triage unavailable". Ticket creation never depends on AI.

### 4.2 Agent asks for a reply draft

1. `POST /api/v1/tickets/{id}/ai/draft` (agent only).
2. API builds context: ticket thread, customer profile, retrieved knowledge chunks.
3. Claude generates the draft with native citations. Response is streamed (SSE) to the
   AI panel.
4. Agent edits and sends. The send request carries `ai_run_id`. The backend records
   whether the draft was accepted unchanged, edited (with edit distance), or discarded.

### 4.3 Widget visitor chats with the bot

1. Widget script injects an iframe → `/embed/{public_key}` page.
2. `POST /api/v1/widget/{public_key}/conversations` → conversation + short-lived conversation
   token (scoped to that conversation only).
3. Each message → `POST .../messages` → SSE stream of the agent loop (retrieve → answer with
   citations, or call a tool such as `escalate_to_human`).
4. On escalation or low confidence, the conversation is converted into a ticket containing the
   transcript and AI summary, and the visitor is asked for an email if unknown.

---

## 5. Technology stack

Versions are pinned at setup time (Phase 4) from the official registries and recorded in the
lock files. Majors listed here were checked in December 2026.

| Area | Choice | Notes |
|---|---|---|
| Language/runtime | Python 3.13 | Widest wheel support for the ML/ONNX deps. |
| Package manager | uv | Lock file, fast installs, also used in Docker builds. |
| Web framework | FastAPI + Uvicorn | OpenAPI generated from code. |
| Validation | Pydantic v2 + pydantic-settings | Settings fail fast on missing or weak secrets. |
| ORM / migrations | SQLAlchemy 2.1 (async, asyncpg) + Alembic | 2.1 stable since Sep 2026. |
| Database | PostgreSQL 18 + pgvector | `uuidv7()` built into PG18; HNSW indexes; RLS. |
| Queue | Taskiq + taskiq-redis | Async-native and actively maintained (arq is maintenance-only). |
| Cache / pub-sub | Redis 7+ | |
| LLM SDK | `openai` (official Python SDK, async client; was `anthropic`, see ADR-011) | No LangChain/LlamaIndex, see decisions. |
| Embeddings / rerank | fastembed (ONNX, no PyTorch) | Default candidates: `BAAI/bge-small-en-v1.5` (384-d) and a MiniLM/BGE cross-encoder. Final pick by retrieval eval in Phase 5. |
| Document parsing | pypdf, python-docx, stdlib csv, trafilatura (URLs) | All permissively licensed. |
| Auth crypto | argon2-cffi (Argon2id), PyJWT | |
| Logging / tracing | structlog (JSON), OpenTelemetry SDK | OTel export is optional via env. |
| Lint / types / tests | ruff, pyright, pytest, pytest-asyncio, httpx | |
| Frontend | Next.js 16 (App Router), React 19, TypeScript | See [05-frontend-architecture.md](05-frontend-architecture.md). |
| UI | Tailwind CSS v4, shadcn/ui (Base UI), lucide, Recharts | |
| Data fetching | TanStack Query + `openapi-fetch` with types from `openapi-typescript` | One typed API contract. |
| Forms | react-hook-form + zod | |
| Frontend tests | Vitest + Testing Library, Playwright (E2E) | |
| Containers | Docker, Docker Compose | api, worker, web, postgres, redis, mailpit |
| CI | GitHub Actions | lint, types, tests, migrations, retrieval eval, build |

---

## 6. Cross-cutting concerns

| Concern | Approach |
|---|---|
| **Tenancy** | Every tenant-owned row has `org_id`. Services always filter by the caller's org. PostgreSQL RLS policies enforce the same rule as a second layer (see [02-database-schema.md](02-database-schema.md#tenancy-and-row-level-security)). |
| **Authorization** | Role → permission map in code (`tickets:assign`, `knowledge:write`, …). FastAPI dependencies check permissions; services re-check ownership (e.g. a customer can only read their own tickets). |
| **Errors** | RFC 9457 `application/problem+json` with a stable `code` field. Unexpected errors return a generic 500 with a `request_id`; details go to logs only. |
| **Observability** | Request ID + trace ID on every log line, OTel spans for HTTP, DB, Redis, LLM and retrieval; `ai_runs` table for LLM tokens, cost, latency and outcome. `/health/live` and `/health/ready`. |
| **Configuration** | pydantic-settings from environment; `.env.example` documents every variable; production refuses to start with default secrets. |
| **AI degradation** | Every AI feature has a defined behavior when the LLM is not configured, rate-limited, or failing (see [04-ai-pipeline.md](04-ai-pipeline.md#9-reliability-fallbacks-and-degradation)). |
| **Background work** | Idempotent tasks keyed by entity ID + version, bounded retries with backoff, dead-letter logging, scheduled tasks for SLA checks and re-crawls. |

---

## 7. Deployment topology

**Local development (Docker Compose)**

| Service | Port | Notes |
|---|---|---|
| web | 3000 | `next dev` |
| api | 8000 | `uvicorn --reload`, OpenAPI docs at `/api/docs` (dev only) |
| worker | n/a | `taskiq worker` + scheduler |
| postgres | 5432 | `pgvector/pgvector:pg18` |
| redis | 6379 | |
| mailpit | 8025 | Captures outgoing email for testing |

A machine without Docker can run Postgres 18 natively and only needs Redis from another
source. Phase 4 documents both.

**Production (decided in Phase 7).** Requirements: one container image for api and worker,
one for web; managed Postgres with pgvector; managed Redis; S3-compatible storage; HTTPS on a
single domain (web proxies `/api`). Candidates are compared in Phase 7 on cost and
operational simplicity for a portfolio demo.

---

## 8. What happens to v1 code

| v1 part | Fate |
|---|---|
| `backend/` (NestJS + Prisma) | Replaced by the FastAPI backend. Kept in git history (commit `69d788e`, the last v1 commit). Domain rules (roles, statuses, priorities, ownership checks, validation limits) are carried into v2. |
| `ai-service/` | Removed. Its keyword rules are replaced by real LLM features; the embedding role moves into `ai/retrieval`. |
| `frontend/` | Rebuilt on a component architecture with a typed API client. The green brand identity is kept as the starting point for the design system. |
| Screenshots, README | Replaced in Phase 7 with screenshots of v2 and a README that only claims what exists. |
