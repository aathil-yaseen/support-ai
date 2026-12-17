# SupportAI

AI-powered customer support and ticket management for small support teams: a shared inbox,
a knowledge base the AI answers from (with citations), and AI help for agents that is measured,
not assumed.

> **Status: v2 rewrite in progress (branch `v2`).** Milestone **M1 Foundation** is complete
> (multi-tenant workspaces, secure authentication, team invitations, roles, audit log, app shell),
> and **M2 Tickets** is half done: the shared inbox and ticket workspace work; SLA targets,
> routing, live updates, email notifications and the customer portal come next. The knowledge
> base and AI features arrive in M3 and M4 (see the
> [roadmap](docs/architecture/README.md#implementation-roadmap)). The original v1 (NestJS +
> separate Python AI service) is on the `master` branch.

## What works today (M1 and the first half of M2)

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
- **Inbox.** Views for my open tickets, unassigned, all open, waiting on customer and resolved,
  with counts, paging and search by words, #number or customer email.
- **App.** Responsive UI with light and dark themes; every screen uses live API data.

## Architecture

```
Browser ── Next.js 16 (UI, /api proxy) ── FastAPI (API) ── PostgreSQL 18 (+ RLS, pgvector)
                                              │
                                              └── Redis ── Taskiq worker (emails, later AI jobs)
```

A single Python backend (modular monolith: API + background worker) replaces v1's two services.
Full design: [docs/architecture](docs/architecture/README.md), including the
[v1 audit](docs/architecture/00-v1-audit.md) and [decision records](docs/architecture/decisions.md).

| Layer | Technology |
|---|---|
| Frontend | Next.js 16, React 19, TypeScript, Tailwind CSS 4, shadcn/ui (Base UI), TanStack Query, react-hook-form + zod, typed client generated from OpenAPI |
| Backend | Python 3.13, FastAPI, Pydantic 2, SQLAlchemy 2.1 (async), Alembic, Taskiq, structlog |
| Data | PostgreSQL 18 with row-level security and pgvector, Redis |
| Quality | pytest (unit + integration against real Postgres), ruff, pyright, ESLint, GitHub Actions |
| Planned (M3–M4) | Anthropic Claude for triage, summaries, grounded replies and the chatbot; local embeddings with hybrid search and reranking |

## Running it

### Option A: Docker (recommended)

Requires [Docker Desktop](https://www.docker.com/products/docker-desktop/).

```bash
docker compose up --build
```

- App: http://localhost:3000 (create a workspace on the sign-up page)
- API docs: http://localhost:3000/api/docs
- Test inbox for reset and invitation emails: http://localhost:8025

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
uv run taskiq worker supportai.worker.broker:broker supportai.worker.tasks   # emails

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev                                          # app on :3000
```

With the default `EMAIL_BACKEND=console`, reset and invitation links are printed in the worker's
log. Configuration is documented in [.env.example](.env.example).

## Tests and checks

```bash
cd backend
uv run pytest            # unit + integration (needs the local database from step 1)
uv run ruff check . && uv run pyright

cd ../frontend
npm run lint && npm run typecheck && npm run build
```

The integration suite covers registration, sign-in, refresh-token rotation and reuse detection,
password reset, invitations, role and access changes, audit logging, cross-workspace isolation
(through the API and directly against row-level security), and a check that every API route
requires authentication unless it is on an explicit public list. CI runs all of it on every push.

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
