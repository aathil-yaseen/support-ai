# Design decisions

Short records of the decisions that shape SupportAI. Each one gives the context, the decision,
and the trade-offs.

## 1. One Python backend as a modular monolith

**Context.** The product needs a REST API, a WebSocket hub, background jobs, and AI code that
works close to tenant data.

**Decision.** A single FastAPI codebase with one package per domain, deployed from one image as
three processes: API, worker and scheduler.

**Trade-offs.** One authentication model, one deployment unit, and no internal network hop
between the API and the AI code. If part of the system ever needs independent scaling (for
example, self-hosted GPU inference), it can be split out along the existing package boundaries.

## 2. PostgreSQL with pgvector and full-text search, no separate vector database

**Context.** Retrieval must filter by workspace and visibility, and stay consistent when
documents are updated or deleted.

**Decision.** Store embeddings in pgvector (HNSW) next to the relational data, use built-in
`tsvector` for keyword search, and merge the two with reciprocal rank fusion.

**Trade-offs.** Deleting a document deletes its chunks in the same transaction, row-level
security covers vectors too, and there's one system to back up and run. A dedicated vector
engine might be faster at hundreds of millions of vectors, a scale this product doesn't target.

## 3. Official SDK and a thin gateway, no LangChain or LlamaIndex

**Context.** The AI pipeline is retrieve, generate and validate, plus a small tool loop.

**Decision.** Call the OpenAI Responses API through the official `openai` SDK, with one small
in-house gateway that handles budgets, structured outputs, outcome checks and run logging.

**Trade-offs.** Every step is explicit, testable and debuggable, with fewer dependencies and
direct access to provider features. Adding a second provider would mean a second
implementation behind the gateway.

## 4. One model per feature, set by configuration

**Decision.** Triage, summaries, drafts and chat each have their own model setting. All of them
default to `gpt-6.2-sol`, and each feature also has its own reasoning effort (low for triage,
summaries and chat; medium for drafts).

**Trade-offs.** Moving a high-volume feature such as triage to a cheaper model is a one-line
change, but it should only happen once the AI eval shows quality holds.

## 5. Local embeddings with fastembed

**Decision.** Embed with `BAAI/bge-small-en-v1.5` (384 dimensions) on CPU through fastembed
(ONNX Runtime, no PyTorch). Cross-encoder re-ranking is available but off by default.

**Trade-offs.** No per-call cost, no knowledge-base text sent out for embedding, and small Docker
images. The retrieval eval measured the choice: re-ranking added about 0.8 s per query
without improving ranking on the sample corpus, so it stays optional.

## 6. Citations through structured output

**Context.** The model has to say which passages each part of an answer relies on, in a form
the application can check.

**Decision.** Drafts and chat answers are structured outputs split into segments, and each
segment lists its sources (passage numbers for drafts, `kb://` ids for chat). Citations of
passages that were never sent are dropped before the answer is shown.

**Trade-offs.** Citations always point to real passages and render as links. Whether a cited
passage fully supports its sentence is measured by the AI eval rather than enforced by the API.

## 7. A self-hosted tool loop for the customer chat

**Context.** The chat tools query the database as the signed-in customer, inside the tenant
context.

**Decision.** Run the loop in the API process with strict function schemas, at most 4 model
calls per message, and the history replayed exactly as the model returned it.

**Trade-offs.** Tools run with the same authorization and row-level security as the rest of the
API, latency stays low, and everything is logged in one place. The loop code is ours to
maintain, but it is small and well tested.

## 8. Taskiq and Redis for background jobs

**Decision.** Taskiq, which is async-native and actively maintained, on a Redis broker. The
same Redis also carries pub/sub for live updates.

**Trade-offs.** Jobs use the same async code style as the API. Delivery is at least once, so
every job is safe to run twice.

## 9. Multi-tenant from the start, enforced by row-level security

**Decision.** Workspaces are the tenant boundary. Every tenant table has `org_id`, the
application filters by it, and PostgreSQL row-level security enforces isolation as a second
layer, through a per-transaction setting and a database role that doesn't own the tables.

**Trade-offs.** A forgotten filter returns nothing instead of leaking data, and isolation can be
tested directly. The cost is a little more setup: two database roles, a few
`SECURITY DEFINER` functions for lookups before sign-in, and an explicit tenant context in
every job.

## 10. Short-lived access tokens in memory, rotating refresh tokens in a cookie

**Decision.** A 15-minute access token held in memory, and a rotating refresh token in an
HttpOnly `SameSite=Strict` cookie with reuse detection. The web app proxies `/api`, so the
cookie is same-origin and no CORS is needed.

**Trade-offs.** Injected scripts can't read a long-lived credential, sessions can be revoked,
and a stolen refresh token is detected when it's reused. The price is a refresh request on page
load, and the web tier sits in the API request path.
