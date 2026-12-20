# SupportAI

[![CI](https://github.com/aathil-yaseen/support-ai/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/aathil-yaseen/support-ai/actions/workflows/ci.yml)

**A multi-tenant customer support platform with grounded AI assistance.** Support teams work
tickets in a shared inbox with SLA tracking and live updates. Customers get a self-service portal
and an AI assistant that answers only from the team's knowledge base, cites its sources, and hands
off to a person when it can't help. Every AI call is logged, budgeted and measurable.

![Command center](docs/screenshots/home.png)

## Highlights

- **Grounded, cited AI.** Reply drafts and chat answers come back as structured output where each
  part lists the knowledge-base passages it relies on, and passages that were never sent are
  dropped, so a citation always points to something that exists.
- **Hybrid retrieval with a CI quality gate.** pgvector semantic search and PostgreSQL full-text
  search are merged with reciprocal rank fusion. A 50-question retrieval eval runs in CI and
  fails the build if quality drops.
- **Safe tool use.** The customer chat agent runs a bounded tool loop where every tool acts as the
  signed-in customer, whatever the model asks for. It can't reach other customers' data or
  internal articles.
- **Tenant isolation in two layers.** Every query filters by workspace, and PostgreSQL row-level
  security blocks cross-tenant reads even if a filter is missed. Tests check both layers.
- **Production-minded.** Rotating refresh tokens with reuse detection, rate limiting, SSRF-safe
  URL imports, content-checked uploads, an append-only audit log, Docker images, and CI that runs
  lint, type checks, 149 backend tests, end-to-end tests and accessibility checks.

## Screenshots

| Inbox | Ticket workspace |
|---|---|
| ![Inbox](docs/screenshots/inbox.png) | ![Ticket](docs/screenshots/ticket.png) |
| **Knowledge base** | **Search playground** |
| ![Knowledge base](docs/screenshots/knowledge.png) | ![Search](docs/screenshots/search.png) |
| **Analytics** | **Customer portal** |
| ![Analytics](docs/screenshots/analytics.png) | ![Portal](docs/screenshots/portal.png) |

## Features

### Ticketing
- Shared inbox with queues (mine, unassigned, open, SLA at risk, SLA missed, waiting on customer,
  resolved) and search by words, `#number` or customer email.
- Ticket workspace with public replies, internal notes, attachments, priority, assignee, tags
  and a full timeline. The API enforces the status lifecycle.
- SLA targets for first reply and resolution per priority, counted in calendar time or in the
  workspace's business hours and time zone. The clock pauses while a ticket waits on the
  customer. A scheduled job records missed targets and notifies the assignee.
- Automatic routing to the available agent with the fewest open tickets, up to a per-agent limit.
- Live updates over WebSocket, with toasts for new tickets, assignments and missed SLAs.
- Email notifications for customers and agents.

### Customer portal
- Per-workspace help center (`/portal/<workspace>`) with email-verified customer accounts.
- Customers open requests with attachments, follow public replies (never internal notes), reply
  and rate resolved requests.
- While a customer writes a request, matching help articles are suggested. Deflection is counted
  only when the customer confirms an article answered the question.

### Knowledge base and search
- Import PDF, Word, text, Markdown and CSV files, public web pages, FAQs and in-app articles.
- A background worker extracts the text, splits it by headings, and embeds each chunk locally
  with `BAAI/bge-small-en-v1.5` (fastembed, ONNX on CPU, no external API).
- Versioned re-indexing: a new version is published in one transaction, so search never sees a
  half-indexed document, and unchanged text is not embedded again.
- Public and internal visibility. Customers only ever search public content; the filter is
  applied in SQL.
- A search playground shows which passages were found, their similarity, their rank in each
  method, and the time taken.

### AI features (OpenAI Responses API)
- **Triage:** new tickets are classified in the background (priority, sentiment, intent,
  language, summary, urgency signals, suggested tags) with schema-enforced structured outputs.
  Deterministic rules sit on top: security, outage or data-loss signals mean at least High
  priority, and AI never overrides a priority an agent set.
- **Reply drafts with citations**, grounded in retrieved passages. Agents review and edit every
  draft; nothing is sent automatically.
- **Thread summaries** on demand.
- **Similar tickets** from local embeddings, with no AI call.
- **Customer chat assistant** with four tools (search the help center, list my requests, check a
  request, hand off to a person). It is limited to 4 model calls per message, and "Talk to a
  person" works with one click even when AI is off.
- **Usage and cost tracking:** every call is recorded with model, tokens, estimated cost, latency,
  status and the passages used. A daily token budget per workspace stops AI calls once reached.
- **Clean failure handling:** refusals, truncated replies, invalid output and API errors are
  recorded and shown as errors, never as results. Without an API key, the AI features are
  switched off and say so, and everything else keeps working.

### Analytics and administration
- Dashboard with ticket volume, backlog, first-response and resolution times (median and 90th
  percentile), SLA attainment, customer ratings and a per-agent breakdown, all computed in SQL.
  CSV export is audited.
- Roles (Owner, Admin, Agent), email invitations, multiple workspaces per user, and an audit
  log the application's database role cannot modify.
- Responsive UI with light and dark themes.

## Retrieval evaluation

A fixed sample knowledge base (a fictional invoicing app: 9 help documents and 6 FAQs) and 50
labelled questions, 5 of them deliberately unanswerable. `pytest -m eval` indexes the corpus
with the real embedding model, scores each search method and writes
[backend/eval/RESULTS.md](backend/eval/RESULTS.md).

| Method | Hit@1 | Hit@5 | MRR | Unanswerable returns nothing | Median latency |
|---|---|---|---|---|---|
| Semantic only | 91% | 100% | 0.96 | 100% | 11 ms |
| Keyword only | 73% | 87% | 0.79 | 100% | 12 ms |
| **Hybrid (default)** | 91% | 98% | 0.94 | 100% | 13 ms |
| Hybrid + cross-encoder re-ranking | 91% | 96% | 0.94 | 100% | 790 ms |

On this small corpus, re-ranking adds about 0.8 s per query on CPU without improving the
ranking, so it is off by default (`RERANK_MODEL` turns it on). Hybrid search is the default
because the keyword side finds exact terms, such as error codes and invoice numbers, that
embeddings can miss. The set is a regression check written for this corpus, not a general
benchmark.

An AI eval with 30 labelled triage tickets and 22 chat cases (cited answers, questions that
must be declined, and prompt-injection and data-leak attempts) uses deterministic checks. It
calls the paid API, so it only runs when you ask for it:
`EVAL_OPENAI_API_KEY=... uv run pytest -m ai_eval -s`.

## Architecture

```mermaid
flowchart LR
  B[Browser] --> W["Next.js 16<br/>UI + /api proxy"]
  W --> A["FastAPI<br/>REST + WebSocket"]
  A --> P[("PostgreSQL 18<br/>RLS + pgvector")]
  A --> R[(Redis)]
  R --> K["Taskiq worker + scheduler<br/>email · SLA job · ingestion · triage"]
  K --> P
  A -. optional .-> O[OpenAI API]
  K -. optional .-> O
```

The backend is a modular monolith: one FastAPI codebase that runs as the API, a background
worker and a scheduler. Redis carries the job queue and the pub/sub that drives live updates.
The browser only talks to the Next.js origin, which proxies `/api`, so the refresh cookie can be
`SameSite=Strict` and no CORS is needed.

| Layer | Technology |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, shadcn/ui (Base UI), TanStack Query, react-hook-form + zod, Motion, typed client generated from OpenAPI |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2 (async), Alembic, Taskiq, structlog |
| Data | PostgreSQL 18 with row-level security and pgvector (HNSW), Redis |
| Retrieval | fastembed (`bge-small-en-v1.5`, local ONNX), PostgreSQL full-text search, reciprocal rank fusion, optional cross-encoder re-ranking |
| AI | OpenAI Responses API via the official `openai` SDK: structured outputs, function calling, per-feature reasoning effort |
| Quality | pytest against real PostgreSQL, Playwright + axe-core, ruff, pyright, ESLint, GitHub Actions |

More detail: [Architecture](docs/architecture.md) · [AI design](docs/ai.md) ·
[Security](docs/security.md) · [Design decisions](docs/decisions.md)

## Getting started

### With Docker (recommended)

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
docker compose up --build
```

| Service | URL |
|---|---|
| App | http://localhost:3000 |
| API docs (OpenAPI) | http://localhost:3000/api/docs |
| Test inbox (Mailpit) | http://localhost:8025 |

The AI features are optional. To turn them on, put `OPENAI_API_KEY=...` in a `.env` file in the
repository root before starting the stack.

To load a demo workspace with a team, help articles, customers and tickets:

```bash
cd backend
uv run python scripts/seed_demo.py
```

The script signs up through the public API and confirms emails through Mailpit. It writes the
demo accounts to `backend/var/demo-accounts.txt`.

### Local development

Requires PostgreSQL 18 with pgvector, Redis, [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
# Database roles and databases (once, as a PostgreSQL superuser)
psql -U postgres -h localhost -f infra/local/setup_local_db.sql

# Backend
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn supportai.main:app --reload                                            # API on :8000
uv run taskiq worker supportai.worker.broker:broker supportai.worker.tasks            # background jobs
uv run taskiq scheduler supportai.worker.scheduler:scheduler supportai.worker.tasks   # SLA job

# Frontend
cd frontend
npm install
npm run dev                                                                            # app on :3000
```

All settings are documented in [.env.example](.env.example). With the default
`EMAIL_BACKEND=console`, emails are printed in the worker log. The first indexing run downloads
the embedding model (about 67 MB) into `backend/var/models`.

## Testing

```bash
# Backend
cd backend
uv run ruff check . && uv run pyright
uv run pytest              # unit + integration tests against PostgreSQL
uv run pytest -m eval -s   # retrieval eval with the real models

# Frontend
cd frontend
npm run lint && npm run typecheck && npm run build
npm run test:e2e           # Playwright end-to-end + accessibility
```

- **Integration tests** cover authentication and token rotation, invitations and roles,
  cross-workspace isolation through the API and directly against row-level security, the
  ticket lifecycle, SLA and business-hours arithmetic, routing, WebSocket updates, the customer
  portal, knowledge ingestion and search, and the AI features against a scripted OpenAI stand-in
  that returns real SDK response types. A route test fails if any endpoint lacks authentication
  and isn't on an explicit public list.
- **End-to-end tests** run the real API and a production build of the web app, and drive
  Chromium through agent and customer journeys. Every main page is checked with axe-core for
  WCAG 2.2 A/AA issues.
- **CI** runs all of the above on every push, builds both Docker images, and checks that the
  generated API types match the OpenAPI schema.

## Deployment

`docker-compose.prod.yml` turns the same stack into a single-server production setup:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Production mode enables secure cookies and JSON logs and hides the API docs. It refuses to start
without the required secrets, exposes only the web app, and keeps PostgreSQL and Redis on the
internal network. Put an HTTPS reverse proxy in front of port 3000.

## Project structure

```
backend/
  src/supportai/     FastAPI app, one package per domain (auth, orgs, tickets, portal,
                     knowledge, ai, analytics, audit, realtime, worker)
  alembic/           Database migrations, including row-level security policies
  tests/             Unit and integration tests
  eval/              Retrieval and AI evaluation datasets and results
  scripts/           Demo seed, OpenAPI export, end-to-end test server
frontend/
  src/app/           Next.js routes: staff app, auth, customer portal, legal pages
  src/components/    UI components and the design system
  src/lib/           API client (generated types), auth, realtime, feature hooks
  e2e/               Playwright tests
docs/                Architecture, AI design, security, decisions, screenshots
infra/local/         Local database setup
```

## Current limitations

- The AI features are fully tested against a scripted stand-in for the OpenAI API but haven't
  been evaluated against the live API yet, so there are no real AI eval numbers.
- There is no public deployment yet. Uploaded files are stored on a local volume, and backups
  are not set up.

## Author

**Aathil Yaseen**, BSc (Hons) Electronics and Computer Science, University of Kelaniya
