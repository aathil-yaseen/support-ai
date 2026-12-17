# SupportAI v2 — Architecture

| Doc | Contents |
|---|---|
| [00-v1-audit.md](00-v1-audit.md) | What v1 was, what was broken, what is kept |
| [01-system-architecture.md](01-system-architecture.md) | Components, module layout, request flows, stack, deployment |
| [02-database-schema.md](02-database-schema.md) | Tables, indexes, ticket lifecycle, tenancy and RLS |
| [03-api-design.md](03-api-design.md) | REST conventions, endpoints, permissions, WebSocket and SSE events |
| [04-ai-pipeline.md](04-ai-pipeline.md) | Ingestion, hybrid retrieval, triage, copilot, chatbot agent, guardrails, evaluation, observability |
| [05-frontend-architecture.md](05-frontend-architecture.md) | Routes, screens, code structure, state, auth, design system, widget |
| [06-security.md](06-security.md) | Threat model, auth, authorization, uploads, SSRF, rate limits, security tests |
| [decisions.md](decisions.md) | Architecture decision records (ADR-001 … ADR-010) |

## Implementation roadmap

Each milestone ends with working, tested features in the UI, not just APIs. Scope marked
*(optional)* is built only after the essentials are done.

| Milestone | Scope | Done when |
|---|---|---|
| **M1 Foundation** | Repo restructure (`backend/`, `frontend/`, `infra/`), uv project, Docker Compose (postgres, redis, mailpit), FastAPI app factory, settings, logging, errors, Alembic baseline with RLS + roles, auth (register org, login, refresh rotation, logout, password reset, invitations), permissions, CI (ruff, pyright, pytest, migrations), Next.js shell with design tokens, auth pages and typed API client | A new user can register an org, invite an agent, both can log in; isolation and auth tests pass in CI |
| **M2 Tickets** | Customers, tickets, messages + internal notes, attachments, lifecycle state machine, events/timeline, tags/categories, SLA policies + SLA job, routing, WebSocket hub, notifications, email via SMTP, portal (customer tickets, CSAT), agent inbox and ticket workspace | Full ticket flow works between portal and agent workspace with live updates |
| **M3 Knowledge & retrieval** | Sources (file/URL/FAQ/article), ingestion worker, parsers, chunking, embeddings, versioning/deletion, hybrid search + rerank, retrieval playground, deflection on portal, retrieval eval dataset + CI gate | Uploaded docs are searchable with measured Recall@5 |
| **M4 AI features** | LLM gateway, prompt registry, `ai_runs`, triage + duplicates, summaries, grounded reply drafts with citations, chatbot agent (portal + widget) with tools and handoff, budgets, fallbacks, guardrails, AI analytics, triage/answer/safety eval suites | AI features work end to end with eval reports |
| **M5 Analytics & polish** | Analytics endpoints + dashboards + CSV export, audit log UI, settings screens, dark mode, responsive pass, empty/error/loading states everywhere | Every screen has real data and all states |
| **M6 Testing & production** | Playwright E2E, accessibility checks, load sanity test, security review, production Docker images, deployment, demo seed via APIs, README with real eval numbers and screenshots | Public demo deployed; CI green |
| *(optional)* | Ticket merge UI polish, skill-based routing, inbound email, multi-page crawling, KB article suggestions from resolved tickets, webhooks + API keys, UI translations, Langfuse | — |
