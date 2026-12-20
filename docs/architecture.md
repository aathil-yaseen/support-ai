# Architecture

SupportAI is a modular monolith. One Python codebase runs as three processes (the API, a
background worker and a scheduler) next to a Next.js web app, PostgreSQL and Redis.

## System overview

```mermaid
flowchart LR
  subgraph Clients
    S[Staff app]
    C[Customer portal]
  end
  S & C --> W["Next.js<br/>UI + /api rewrite"]
  W -->|REST, WebSocket| A[FastAPI API]
  A --> P[("PostgreSQL 18<br/>row-level security<br/>pgvector + full-text")]
  A <-->|jobs, pub/sub| R[(Redis)]
  R --> K[Taskiq worker]
  T[Taskiq scheduler] --> R
  K --> P
  K --> M[SMTP]
  A -. AI calls .-> O[OpenAI API]
  K -. triage .-> O
```

| Process | Responsibility |
|---|---|
| **web** (Next.js) | Renders the staff app, the customer portal and the legal pages. It proxies `/api/*` to the API, so the browser only ever talks to one origin. |
| **api** (FastAPI) | REST endpoints, the WebSocket hub, authentication and authorization, search, and on-demand AI (drafts, summaries, chat). |
| **worker** (Taskiq) | Email delivery, knowledge ingestion (parse, chunk, embed), and new-ticket analysis (embedding and AI triage). |
| **scheduler** (Taskiq) | Runs the ticket maintenance job every minute: it records missed SLA targets and closes tickets that have been resolved for 7 days. |

Every process is built from the same backend image. Jobs are written to be safe to run twice,
because the broker can deliver a message again after a failure.

## Backend layout

```
backend/src/supportai/
├── core/           settings, database sessions and tenant context, errors, logging,
│                   security helpers, rate limiting, permissions
├── auth/           sign-up, sign-in, refresh-token rotation, password reset, invitations
├── orgs/           workspaces, members, roles, availability, settings
├── customers/      customer records
├── tickets/        tickets, messages, notes, tags, SLA clock, routing, timeline
├── files/          attachment upload, validation and authorized download
├── portal/         customer accounts and the customer-facing ticket API
├── knowledge/      sources, parsing, chunking, embeddings, hybrid search, portal suggestions
├── ai/             model gateway, prompts, triage, summaries, drafts, chat assistant, usage
├── analytics/      dashboard metrics and CSV export (computed in SQL)
├── audit/          append-only audit log
├── notifications/  email templates and delivery
├── realtime/       WebSocket hub over Redis pub/sub
└── worker/         Taskiq broker, tasks and schedule
```

Each domain package holds its own SQLAlchemy models, Pydantic schemas, service functions and
router. Routers stay thin: they resolve the principal, check permissions and call the service.

## Request flows

### A customer opens a request

1. The portal posts the request to `/api/v1/portal/{slug}/tickets` with the customer's token.
2. The API creates the ticket and its first message in one transaction, sets SLA due dates,
   routes it to an available agent if possible, and writes timeline events.
3. After commit it publishes `ticket.created` on the workspace's staff channel and queues two
   jobs: a confirmation email, and ticket analysis.
4. The worker embeds the ticket for similar-ticket search and, when AI is configured, triages
   it with structured outputs.
5. Open inboxes receive the WebSocket event and refetch through the normal API.

### An agent asks for a reply draft

1. `POST /api/v1/tickets/{id}/ai/draft` checks the agent's permission, the workspace's AI
   configuration and its daily token budget.
2. The ticket's question is searched in the knowledge base (hybrid search, public and internal
   content, since the reader is staff).
3. The passages, the conversation and any instruction from the agent go to the model, which
   returns structured segments that each cite passage numbers.
4. Citations of passages that were never sent are dropped, the run is recorded in `ai_runs`,
   and the agent gets an editable draft with links to its sources.

### Live updates

Each WebSocket connection is opened with a short-lived (30 s), single-use ticket, so the
session is checked again on every reconnect. Events are published to Redis channels
(`org:{id}:staff` and `org:{id}:customer:{id}`) and forwarded by whichever API replica holds
the socket. Events carry ids and short labels only, and clients refetch the data through the
permission-checked API.

## Data model

PostgreSQL 18 holds everything, including vectors. Primary keys are UUIDv7 (time-ordered and
not guessable), and tickets also get a per-workspace number (`#42`) for display.

| Area | Tables |
|---|---|
| Identity | `users`, `organizations`, `memberships`, `invitations`, `refresh_tokens`, `auth_tokens` |
| Tickets | `customers`, `tickets`, `ticket_messages`, `ticket_events`, `attachments`, `tags`, `sla_policies`, `csat_ratings`, `org_counters` |
| Knowledge | `knowledge_sources`, `knowledge_source_versions`, `knowledge_chunks` (with `vector(384)` and `tsvector` columns), `knowledge_suggestion_sessions` |
| AI | `ai_runs`, `ticket_insights` (triage, summary, embedding), `conversations`, `conversation_messages` |
| Audit | `audit_logs` |

Migrations are managed with Alembic. CI runs `alembic check` to make sure the models and the
migrations agree.

## Multi-tenancy

A workspace (organization) is the tenant boundary, and isolation is enforced twice:

1. **In the application.** Every service function filters by `org_id`.
2. **In the database.** Each request and each job runs `set_config('app.org_id', ...)` for the
   current transaction, and a row-level security policy on every tenant table only matches that
   workspace. The API connects as `supportai_app`, a role that does not own the tables, so the
   policies always apply. If the setting is missing, the policy matches nothing.

Lookups that have to happen before the tenant is known, such as resolving an invitation token,
go through a few narrow `SECURITY DEFINER` functions instead of disabling RLS. The app role has
no `UPDATE` or `DELETE` on `audit_logs`.

## Frontend

- **Next.js App Router** with route groups for the staff app (`(app)`), authentication
  (`(auth)`), legal pages (`(legal)`) and the customer portal (`portal/[slug]`).
- **Typed API client:** TypeScript types are generated from the backend's OpenAPI schema
  (`openapi-typescript` and `openapi-fetch`). CI fails if the generated file is out of date.
- **Server state** lives in TanStack Query. WebSocket events invalidate the affected queries
  instead of carrying data.
- **Authentication:** the access token is kept in memory only; the refresh token is an HttpOnly
  cookie scoped to `/api/v1/auth`. Nothing sensitive is stored in `localStorage`.
- **Design system:** shadcn/ui components on Base UI primitives, Tailwind CSS 4 tokens with light
  and dark themes, and Motion for transitions that respect reduced-motion settings.

## Deployment

`docker-compose.yml` runs the full stack locally, including Mailpit for email.
`docker-compose.prod.yml` adapts it for a single server: production settings, required secrets,
only the web app published, and the database and Redis on the internal network. The web image
uses Next.js standalone output, and both images run as non-root users.
