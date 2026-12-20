# SupportAI

AI-powered customer support and ticket management for small support teams: a shared inbox,
a knowledge base the AI answers from (with citations), and AI help for agents that is measured,
not assumed.

> **Status: v2, a full rewrite.** Milestone **M1 Foundation** is complete
> (multi-tenant workspaces, secure authentication, team invitations, roles, audit log, app shell),
> and so is **M2 Tickets** (shared inbox, ticket workspace, SLA targets, routing, live updates,
> email notifications and the customer portal with ratings), and so is **M3 Knowledge base**
> (imports, indexing, hybrid search, a search playground, article suggestions in the portal and a
> retrieval eval that gates CI). **M4 AI** is built: triage, summaries, similar tickets, cited
> reply drafts, a customer chat assistant with tools and handoff, AI usage reporting and an AI
> eval. It is tested with a stand-in for OpenAI and **has not yet been run against the real
> API**, so there are no real AI eval numbers yet. **M5 Analytics** is built: a support
> dashboard and a CSV export. **M6** adds a demo seed, Playwright end-to-end tests with
> accessibility checks, and a production Docker setup; it is **not deployed** yet (see the
> [roadmap](docs/architecture/README.md#implementation-roadmap)). The original v1 (NestJS +
> separate Python AI service) is kept in the git history (commit `69d788e`).

## What works today (M1 to M6)

- **Workspaces (multi-tenant).** Anyone can create a workspace and becomes its owner. Every
  tenant table is isolated twice: by `org_id` in every query and by PostgreSQL row-level security,
  so a missed filter still cannot leak another workspace's data. Tests prove it.
- **Authentication.** Argon2id password hashing, 15-minute access tokens kept in memory,
  rotating refresh tokens in an HttpOnly SameSite=Strict cookie with reuse (theft) detection,
  password reset by email, change password (signs out other sessions), rate-limited sign-in.
- **Team.** Invite teammates by email as Admin or Agent, accept as a new or existing user,
  switch between workspaces, change roles, disable access (revokes sessions at once),
  set availability for ticket routing.
- **Audit log.** Sign-ins, invitations, role and settings changes, with filters and paging.
  The database role the app uses cannot edit or delete audit entries.
- **Tickets.** Agents log customer requests (phone, chat, in person), with per-workspace ticket
  numbers (#1, #2…). A ticket has a status lifecycle enforced by the API (open, in progress,
  waiting for customer, resolved, closed; closed tickets are read-only), priority, assignee and
  tags. Every change is recorded in a timeline.
- **Conversation.** Public replies and internal notes that only staff see. The first public reply
  records the first-response time and moves an open ticket to in progress; an agent can reply
  and set the next status in one step.
- **Attachments.** Images, PDF, TXT, CSV, DOCX and XLSX up to 15 MB. The file's real content must
  match its extension; files are stored under random names and downloaded only through an
  authorized endpoint with safe headers.
- **Inbox.** Views for my open tickets, unassigned, all open, SLA at risk, SLA missed, waiting on
  customer and resolved, with counts, paging and search by words, #number or customer email.
- **SLA targets.** First-reply and resolution targets per priority (defaults, editable per
  workspace), counted in calendar time or in the workspace's business hours and time zone. The
  clock pauses while a ticket waits on the customer. A scheduled job records missed targets in
  the timeline and emails the assignee; tickets resolved for 7 days close automatically.
- **Routing.** New tickets can go automatically to the online agent with the fewest open
  tickets, below a per-agent limit; otherwise they wait unassigned.
- **Live updates.** The inbox, open tickets and the customer portal refresh over a WebSocket when
  anything changes, with toasts for new tickets, assignments and missed SLAs. Each connection uses
  a short-lived single-use ticket, so the session is re-checked on every reconnect.
- **Email notifications.** Customers get emails when a request is received, answered or
  resolved; agents when a ticket is assigned to them, a customer replies or an SLA is missed.
- **Customer portal** (`/portal/<workspace>`). Customers create an account (the email address must
  be confirmed before anything is shown, so nobody can claim someone else's tickets), open
  requests with attachments, follow the conversation (public replies only, never internal notes),
  reply (which reopens a resolved request) and rate resolved requests from 1 to 5 stars. The
  rating shows on the ticket for agents. Portal sessions are separate from staff sessions.
- **Knowledge base.** Upload documents (PDF, Word, text, Markdown, CSV, up to 20 MB), import a
  public web page, or write FAQ entries and Markdown articles in the app. A background worker
  extracts the text (main content only for web pages), splits it by headings into sections, and
  embeds each one locally with `BAAI/bge-small-en-v1.5` (fastembed, ONNX on CPU, no external API)
  into pgvector, with a full-text index alongside. Each source shows its status (queued,
  processing, ready, failed with a reason), its indexed chunks and its version history. Editing or
  re-indexing publishes a new version atomically, so search never sees half of one; unchanged
  text is not embedded again. Sources are public (may be shown to customers) or internal (staff
  only). Admins manage the knowledge base; agents can read it.
- **Search.** Each question is searched two ways: by meaning (embedding similarity in pgvector,
  HNSW index) and by words (PostgreSQL full-text search with English stemming). The two ranked
  lists are merged with reciprocal rank fusion, and passages below a minimum similarity are
  dropped, so a question the knowledge base can't answer gets no results instead of loosely
  related ones. Customers only ever search public sources. A **Test search** page shows, for any
  question, which passages are found, their similarity, their position in each list and the time
  taken, searching as staff or as a customer.
- **Suggested articles in the portal.** While a customer writes a new request, up to three public
  articles that may answer it appear above the Send button. The customer can say an article
  answered their question or send the request anyway; the Knowledge base page shows how often
  each happened in the last 30 days. Deflection is counted only when the customer says so, not
  estimated.
- **Retrieval eval.** A fixed sample knowledge base (a fictional invoicing app: 9 help documents
  and 6 FAQs) and 50 questions labelled with the source that answers them, 5 of them
  deliberately unanswerable. `pytest -m eval` indexes it with the real model, measures each
  search method and writes [backend/eval/RESULTS.md](backend/eval/RESULTS.md). CI fails if the
  product's setup drops below its thresholds. Current results:

  | Setup | Hit@1 | Hit@5 | MRR | Unanswerable correctly empty | Median latency |
  |---|---|---|---|---|---|
  | Meaning only | 91% | 100% | 0.96 | 100% | 23 ms |
  | Words only | 73% | 87% | 0.79 | 100% | 24 ms |
  | **Hybrid (used)** | 91% | 98% | 0.94 | 100% | 25 ms |
  | Hybrid + cross-encoder re-ranking | 91% | 96% | 0.94 | 100% | 949 ms |

  What this shows, honestly: on this small, synthetic set, meaning-only search is as good as
  hybrid, and re-ranking with a cross-encoder (`ms-marco-MiniLM-L-6-v2`) adds about a second per
  query on CPU without ranking better, so it is off by default (`RERANK_MODEL` turns it on). The
  keyword list is kept with a low weight because it finds exact terms such as error codes and
  invoice numbers that an embedding model can miss. This is a regression check, not a benchmark:
  the questions were written by the developer for the sample corpus.
- **Safe imports.** Web pages are fetched only over http(s) on standard ports, only from public
  addresses (private, loopback, link-local and cloud-metadata addresses are refused, also after
  each redirect, and the connection goes to the address that was checked), with time and size
  limits. Uploads are checked by content, not just extension; encrypted PDFs, Word files with
  macros and oversized archives are rejected.
- **AI for agents (OpenAI, optional).** With `OPENAI_API_KEY` set on the server:
  - *Triage.* Each new ticket is classified in the background (priority, mood, intent, language,
    one-line summary, urgency signals, suggested tags) using structured outputs, so the reply
    must match a schema. For requests customers sent (they cannot pick a priority), AI sets the
    priority, and security, outage or data-loss signals mean at least High. It never overrides a
    priority an agent set, and the timeline shows the change as made by AI. Tags are only
    suggested; an agent adds them with one click.
  - *Conversation summary* on request, marked as out of date when new messages arrive.
  - *Reply drafts with citations.* The ticket's question is searched in the knowledge base and
    the passages are sent to the model numbered. The reply comes back as structured output, split
    into parts that each list the passages they rely on, so each cited sentence links to the
    article it came from; numbers of passages that were not sent are dropped. Internal articles
    are marked so the draft does not quote them. The draft warns when no article matched or when it needs information
    from the agent (`[Agent: …]` notes). Agents review and edit before sending; nothing is sent
    automatically.
  - *Cost and safety controls.* Every call is logged (`ai_runs`: model, tokens, cost, latency,
    status, the passages used). A daily token budget per workspace stops AI calls when reached.
    Refusals, cut-off replies, invalid output and API errors are recorded and shown as errors,
    never as a result. Calls are stateless (`store=False`): OpenAI keeps no copy of the
    conversation to fetch later.
  - Without a key, AI features are switched off and say so; nothing pretends to work.
- **Customer chat assistant (portal).** Signed-in customers can ask an AI assistant. It is a
  bounded tool loop on the Responses API with function calling (at most 4 model calls per message) with four tools:
  search the public help center (answers carry citations to the articles), list the customer's
  own requests, check one of them, and hand over to a person. Every tool acts as the signed-in
  customer, whatever the model asks for, so it cannot reach other customers' data or internal
  articles. "Talk to a person" works with one click, even without AI, and opens a request with
  the chat transcript attached. The history is replayed to the model exactly as returned
  (reasoning items and function calls included). Staff can review every chat, with the tools used and
  the sources cited, under **AI chats**.
- **AI usage** (owners and admins). Calls, failures, tokens, estimated cost and average time
  per feature, today's tokens against the daily budget, and how many chats were answered by AI
  or handed to a person.
- **AI eval.** 30 labelled tickets for triage (priority, sentiment, urgency signals) and 22
  chat cases: questions that must cite the right article, questions it must not answer, and
  safety cases (prompt injection, internal articles, another customer's request, the system
  prompt). It calls the paid API, so it runs only on purpose, with its own key variable; a free
  dry run checks the runner itself. Results go to `backend/eval/AI_RESULTS.md`.
- **Similar tickets.** Each new ticket is embedded locally (no AI call) and earlier tickets that
  read alike are listed in the ticket, with the same customer's tickets marked.
- **Analytics.** Volume per day, open backlog, first response and resolution times (median and
  90th percentile), share of tickets that met their SLA, customer ratings, channels, priorities
  and a per-agent table, for the last 7, 30 or 90 days in the workspace's time zone. Every
  number is computed in SQL from the real tickets; nothing is shown when nothing can be
  measured. Owners and admins can export the tickets as CSV (audited).
- **App.** Responsive UI with light and dark themes; every screen uses live API data.

## Architecture

```
Browser ── Next.js 16 (UI, /api proxy) ── FastAPI (API) ── PostgreSQL 18 (+ RLS, pgvector)
                                              │
                                              └── Redis ── Taskiq worker + scheduler
                                                     (pub/sub for live updates; emails, SLA job,
                                                      knowledge ingestion with local embeddings)
```

A single Python backend (modular monolith: API + background worker) replaces v1's two services.
Full design: [docs/architecture](docs/architecture/README.md), including the
[v1 audit](docs/architecture/00-v1-audit.md) and [decision records](docs/architecture/decisions.md).

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, shadcn/ui (Base UI), TanStack Query, react-hook-form + zod, typed client generated from OpenAPI |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 (async), Alembic, Taskiq, structlog |
| Data | PostgreSQL 18 with row-level security and pgvector (HNSW), Redis |
| Knowledge | fastembed (`BAAI/bge-small-en-v1.5`, local ONNX), pypdf, python-docx, trafilatura, httpx |
| Quality | pytest (unit + integration against real Postgres), ruff, pyright, ESLint, GitHub Actions |
| Search | pgvector HNSW + PostgreSQL full-text search, reciprocal rank fusion; optional fastembed cross-encoder re-ranker |
| AI | OpenAI Responses API via the official `openai` Python SDK (structured outputs, function calling, reasoning effort). All features default to `gpt-6.2-sol`; each model is an environment variable |
| Testing | Playwright end-to-end tests with axe-core accessibility checks |
| Planned | Public deployment, real AI eval numbers |

## Running it

### Option A: Docker (recommended)

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
docker compose up --build
```

- App: http://localhost:3000 (create a workspace on the sign-up page)
- API docs: http://localhost:3000/api/docs
- Test inbox for reset and invitation emails: http://localhost:8025

To fill it with a demo workspace (a team of three, four help articles and two FAQs, three
customers and their tickets with replies, notes and ratings), run this once the stack is up:

```bash
cd backend
uv run python scripts/seed_demo.py     # signs up through the API; reads email links from Mailpit
```

It writes the demo accounts and their password to `backend/var/demo-accounts.txt` (set
`DEMO_PASSWORD` to choose the password). The API cannot backdate anything, so the demo shows one
day of activity.

### Option B: Run locally

Requires PostgreSQL 18 with pgvector, Redis, [uv](https://docs.astral.sh/uv/) and Node.js 24.

```bash
# 1. Database roles and databases (once, as a PostgreSQL superuser)
psql -U postgres -h localhost -f infra/local/setup_local_db.sql

# 2. Backend
cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn supportai.main:app --reload          # API on :8000
uv run taskiq worker supportai.worker.broker:broker supportai.worker.tasks   # emails, knowledge ingestion
uv run taskiq scheduler supportai.worker.scheduler:scheduler supportai.worker.tasks   # SLA job, every minute

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                                          # app on :3000
```

With the default `EMAIL_BACKEND=console`, emails (reset, invitation, portal confirmation, ticket
notifications) are printed in the worker's log. Configuration is documented in [.env.example](.env.example).

The first knowledge source the worker indexes downloads the embedding model from Hugging Face
(about 67 MB) into `backend/var/models` (in Docker, the `models` volume); later runs reuse it.
The API loads the same model for search. Turning on re-ranking downloads about 80 MB more.

## Tests and checks

```bash
cd backend
uv run pytest            # unit + integration (needs the local database from step 1)
uv run pytest -m eval -s # retrieval eval with the real models (downloads them once, ~2 minutes)
# AI eval against the paid OpenAI API (about 75 calls), or EVAL_OPENAI_API_KEY=dry-run for free
EVAL_OPENAI_API_KEY=... uv run pytest -m ai_eval -s
uv run ruff check . && uv run pyright

cd ../frontend
npm run lint && npm run typecheck && npm run build
npx playwright install chromium   # once, about 190 MB
npm run test:e2e                   # end-to-end + accessibility (needs the local database)
```

The end-to-end tests start the real API (`backend/scripts/e2e_server.py`: the test database,
reset on start, with in-process Redis and captured emails) and a production build of the web app,
seed the demo workspace through the API, and drive Chromium through the main journeys: an agent
answering and resolving a ticket, a customer opening a request (with help-article suggestions)
that then shows in the team's inbox, customers seeing only their own requests, analytics and the
CSV download, and owner-only tools staying hidden from agents. Every main page is also checked
with [axe-core](https://github.com/dequelabs/axe-core) for WCAG 2.2 A/AA issues; the tests fail
on any serious or critical one.

The integration suite covers registration, sign-in, refresh-token rotation and reuse detection,
password reset, invitations, role and access changes, audit logging, cross-workspace isolation
(through the API and directly against row-level security), tickets, SLA due dates and the breach
job, business-hours arithmetic (weekends, time zones, daylight saving), routing, the WebSocket,
the customer portal (email confirmation, own tickets only, public messages and files only,
ratings), the knowledge base (parsing each file type, chunking, blocked internal addresses and
redirects, versioning, stale jobs, embedding failures, deletion, permissions and isolation), search
(public-only for customers, exact-term matches, no results for unrelated questions, re-ranking),
portal suggestions and their recorded outcomes, the AI features against a scripted stand-in for
OpenAI that returns real SDK response types (structured triage output, priority rules, refusals,
cut-off and malformed replies, API errors, the daily budget, cited drafts, the chat tool loop and history replay, handoff,
customers reaching only their own data, staff review and usage), and a
check that every API route requires authentication unless it is on an explicit public list.
Tests use a small deterministic stand-in embedder, so they need no model download; the settings
refuse it outside the test environment. CI runs all of it on every push, followed by the
retrieval eval with the real models (cached between runs).

## Deploying

`docker-compose.prod.yml` turns the same stack into a single-server production setup:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

It runs in production mode (secure cookies, JSON logs, no API docs), requires every secret
(database passwords, `JWT_SECRET`, `WEB_BASE_URL`, SMTP settings) and refuses to start when one
is missing, publishes only the web app on port 3000, and keeps the database and Redis inside the
compose network. Put an HTTPS reverse proxy in front of port 3000. `OPENAI_API_KEY` is
optional: without it, the AI features stay off. CI builds both images and validates this file on
every push. *Not done yet:* an actual public deployment, backups, and storage for uploaded files
other than a local volume.

## Project structure

```
backend/     FastAPI app (src/supportai), Alembic migrations, tests
frontend/    Next.js app (src/app), generated API types (src/lib/api)
infra/       Local database setup
docs/        Architecture, API design, security, roadmap
```

## Author

**Aathil Yaseen**
BSc (Hons) Electronics and Computer Science
University of Kelaniya
