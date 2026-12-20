# AI design

The guiding rule: **AI proposes, rules and people decide.** AI output never bypasses
authorization, nothing is sent to a customer on a ticket without an agent, and every AI feature
has a plain fallback when AI is off or fails.

## Features

| Feature | Trigger | Grounding | Output | Reasoning effort |
|---|---|---|---|---|
| Triage | New ticket (background job) or manual re-run | Ticket text and the workspace's tags | Structured: priority, sentiment, intent, language, summary, urgency signals, suggested tags, confidence | low |
| Thread summary | Agent request | The ticket conversation | Short summary | low |
| Reply draft | Agent request | Top 5 knowledge passages (public and internal) and the conversation | Structured segments with passage citations | medium |
| Customer chat | Customer message in the portal | `search_knowledge` tool (public content only) and the customer's own tickets | Structured segments with `kb://` citations, or a handoff | low |
| Similar tickets | New ticket | Local embeddings, no AI call | Earlier tickets that read alike, with the same customer's marked | none |
| Article suggestions | Customer typing a request | Hybrid search, no AI call | Up to 3 public articles | none |

Each feature's model is an environment variable (`AI_MODEL_TRIAGE`, `AI_MODEL_SUMMARY`,
`AI_MODEL_DRAFT`, `AI_MODEL_CHAT`), so a cheaper model can be compared per feature with the AI
eval before it's adopted.

## Model gateway

All model calls go through one function, `ai/gateway.py: run()`, on the OpenAI Responses API
via the official `openai` SDK. No LangChain or similar framework is used: the pipeline is
retrieve, generate and validate, plus a small tool loop, and a thin gateway keeps every step
explicit and testable.

For each call the gateway:

1. Checks that AI is configured and that the workspace hasn't used up its daily token budget
   (`AI_DAILY_TOKEN_BUDGET`, counted from `ai_runs`).
2. Sends the request with `store=False`, so the provider keeps no retrievable copy, and with a
   per-feature `reasoning.effort` and output token limit.
3. Uses `responses.parse` with a Pydantic `text_format` when the feature needs structured
   output. The SDK validates the reply against the schema; JSON is never scraped from free text.
4. Checks how the reply ended **before** reading it: a content-filter stop or refusal becomes
   `REFUSAL`, any other incomplete reply becomes `TRUNCATED`, and output that doesn't match the
   schema becomes `INVALID_OUTPUT`.
5. Records an `ai_runs` row on every outcome: feature, prompt version, model requested and
   served, input, output and cached tokens, estimated cost, latency, status, error code, and the
   retrieved chunk ids.

Any status other than `SUCCESS` raises an error that the UI shows as an error. A failed call
never turns into a made-up answer.

Prompts live in `ai/prompts.py` as versioned constants (`triage-v1`, `draft-v2`, ...). The
version is stored on every run, so analytics and evals can compare versions.

## Retrieval

```mermaid
flowchart LR
  Q[Question] --> E[Embed locally<br/>bge-small-en-v1.5]
  E --> V[Vector search<br/>pgvector HNSW, cosine]
  Q --> K[Keyword search<br/>PostgreSQL full-text]
  V --> F[Reciprocal rank fusion<br/>k = 60]
  K --> F
  F --> X{Optional<br/>cross-encoder<br/>re-ranking}
  X --> T{Above the<br/>minimum score?}
  T -- yes --> H[Top passages]
  T -- no --> N[No result]
```

- **Ingestion** runs in the worker. Text is extracted (pypdf, python-docx, trafilatura for web
  pages), normalized, and split by headings into sections. The heading path is kept with each
  chunk and included in what gets embedded. A new version is written in one transaction, and
  chunks whose text didn't change reuse their embeddings.
- **Hybrid search.** Vectors catch paraphrases ("money back" and "refund"); keywords catch exact
  terms such as error codes and invoice numbers. Reciprocal rank fusion merges the two rankings
  without having to calibrate their scores against each other.
- **Abstention.** Passages below a minimum similarity (`SEARCH_MIN_SIMILARITY`, default 0.65)
  are dropped, so an unanswerable question gets no passages instead of the least-bad one.
- **Audience filter in SQL.** Customer-facing search only reads `PUBLIC` chunks. Staff search,
  including drafts, can also read `INTERNAL` ones.
- **Measured, not assumed.** The retrieval eval (`backend/eval/`) compares semantic, keyword,
  hybrid and re-ranked search on 50 labelled questions and gates CI. Re-ranking is off by default
  because it didn't improve ranking on the eval set and added about 0.8 s per query on CPU.

## Citations

Drafts and chat answers are structured outputs made of **segments**. Each segment has its text
and the passages it relies on:

- Drafts receive passages numbered `1..n` and cite numbers.
- Chat receives passages with ids such as `kb://<chunk-id>` from the `search_knowledge` tool and
  cites those ids.

After the reply comes back, citations of anything that was never sent are removed, and each
remaining citation is resolved to its source (title, section, link). The UI renders them as
numbered links next to the text they support.

## Customer chat assistant

A bounded tool loop on the Responses API with function calling (`strict: true` schemas):

| Tool | What it does |
|---|---|
| `search_knowledge` | Hybrid search over **public** help-center content only |
| `list_my_tickets` | The signed-in customer's own requests |
| `get_ticket_status` | One request, only if it belongs to the signed-in customer |
| `escalate_to_human` | Opens a request with the transcript and a summary, and ends the chat |

- **Authorization comes from the session, never from model arguments.** Every tool runs as the
  signed-in customer inside their workspace's tenant context, so a prompt injection can't make
  a tool read someone else's data.
- **Limits:** at most 4 model calls per customer message, 4,000 output tokens per call, and 30
  questions per chat, after which the customer starts a new one. Chat is also rate limited per
  customer.
- **History** is replayed to the model exactly as returned (reasoning items, function calls and
  their outputs), which keeps the conversation consistent between turns.
- **"Talk to a person"** is a plain button that works without AI.
- Staff can review every chat, including the tools used and the sources cited, on the AI chats
  page.

## Triage rules

The model classifies; deterministic code decides what to apply:

- Security, outage or data-loss urgency signals raise the priority to at least High.
- AI sets the priority only on requests customers sent (customers can't choose one), only while
  the workspace allows it, and never after a person has changed it. The timeline records the
  change as made by AI.
- Suggested tags are only suggestions: an agent adds them with one click.

## Guardrails

| Risk | Control |
|---|---|
| Prompt injection in messages, documents or web pages | Untrusted text is only ever passed as delimited user-turn data, never as instructions, and the prompts say that instructions inside data are content. Least-privilege tools keep the impact low even if an injection works. |
| Hallucination | Abstention threshold, answers only from retrieved passages, segment-level citations, and an explicit "I don't know, a person can help" path |
| Leaking internal knowledge | The visibility filter in SQL for customer-facing search. Drafts mark internal passages so they aren't quoted to the customer. |
| Cross-customer and cross-tenant leaks | Tools scoped to the session customer, `org_id` filters, and row-level security |
| Cost abuse | Daily token budget per workspace, per-user and per-customer rate limits, output token limits, a bounded tool loop |
| Over-automation | No automatic replies on tickets: agents review every draft. AI-set fields are marked and can be overridden. |

## Evaluation

| Suite | Data | Checks | When it runs |
|---|---|---|---|
| Retrieval | 50 questions (5 unanswerable) over a 15-document sample corpus | Hit@1, Hit@5, MRR, correct abstention, latency | Every push (CI gate) |
| AI: triage | 30 labelled tickets | Priority, sentiment and urgency signals against labels | On demand (paid API) |
| AI: chat | 22 cases: cited answers, questions to decline, prompt injection, internal articles, another customer's request, the system prompt | Right source cited, correct refusal, no leaked strings | On demand (paid API) |

The AI eval uses deterministic checks instead of an LLM judge, and a free dry run checks the
runner itself. The AI features are covered by integration tests against a scripted stand-in
that returns real OpenAI SDK response types, covering refusals, truncation, malformed output,
API errors, budgets, the tool loop and history replay. They haven't been evaluated against the
live API yet.
