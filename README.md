# FlowForge AI

**Visual AI Workflow Automation & Orchestration Platform**

Built by Oleh Datsyk

FlowForge AI is a full-stack, self-hosted visual automation platform: drag nodes onto a canvas, wire them into a directed graph, and run real workflows with branching, AI orchestration across three providers, webhooks, scheduling, retries, and live execution monitoring over WebSockets. It is an original implementation — the concept sits in the same general space as tools like n8n, Make, or Zapier, but the design, branding, engine, and code are all original to this project.

---

## Table of Contents

- [Overview](#overview)
- [Features](#features)
- [Workflow Concepts](#workflow-concepts)
- [Visual Editor](#visual-editor)
- [Node Architecture](#node-architecture)
- [Node Registry](#node-registry)
- [Workflow Engine](#workflow-engine)
- [DAG Architecture & Topological Sorting](#dag-architecture--topological-sorting)
- [Branching](#branching)
- [Data Mapping / Expression Engine](#data-mapping--expression-engine)
- [AI Nodes & Multi-AI Architecture](#ai-nodes--multi-ai-architecture)
- [Provider Fallback](#provider-fallback)
- [Webhooks](#webhooks)
- [Scheduling](#scheduling)
- [HTTP Integrations](#http-integrations)
- [Execution State](#execution-state)
- [WebSockets](#websockets)
- [Retries](#retries)
- [Security](#security)
- [SSRF Protection](#ssrf-protection)
- [Secret Redaction](#secret-redaction)
- [Technology Stack](#technology-stack)
- [Installation](#installation)
- [Environment Variables](#environment-variables)
- [API Reference](#api-reference)
- [Render Deployment](#render-deployment)
- [Limitations](#limitations)
- [Future Improvements](#future-improvements)

---

## Overview

```
USER
  |
  v
VISUAL WORKFLOW EDITOR  ->  WORKFLOW DEFINITION (nodes + edges, JSON)
  |
  v
VALIDATION (DAG check, config check, expression check)
  |
  v
WORKFLOW ENGINE  ->  dependency graph -> topological layers -> async execution
  |
  v
NODE EXECUTION (registry-resolved executors, real side effects)
  |
  v
STATE MANAGEMENT (per-execution context, node statuses, DB persistence)
  |
  v
REAL-TIME EVENTS (WebSocket broadcast + polling fallback)
  |
  v
EXECUTION HISTORY  ->  RESULT / ERROR
```

Everything above is real. There is no scripted "fake" execution path, no random dashboard numbers, and no draggable box that doesn't map to actual backend behaviour.

## Features

- Visual, pannable/zoomable SVG workflow canvas — no external graph library, no build step
- 22 real node types across Triggers, AI, Logic, Data, Integrations, Storage, Utility, and Notifications
- A true DAG engine: cycle detection, topological sorting, dependency-driven (not canvas-position-driven) execution
- Real branching (Condition, Switch) with correctly tracked skipped nodes
- Concurrent execution of independent branches, bounded by a semaphore
- Multi-provider AI orchestration (OpenAI, Anthropic Claude, Google Gemini) with automatic fallback
- Structured AI outputs (classification, extraction, summarization) with schema coercion
- Secure random webhook URLs with optional HMAC-style shared secret verification
- A lightweight internal scheduler (no Redis/Celery required)
- SSRF-protected HTTP Request node with DNS resolution + redirect validation
- Centralized secret redaction across logs, node output, and API responses
- Live execution monitoring over WebSockets with automatic polling fallback
- Full execution history, per-node inspection, retries, and cancellation
- An AI Workflow Assistant that proposes workflows using only registered node types
- Real analytics computed from the database — never randomly generated

## Workflow Concepts

A **Workflow** has a name, status (`draft` / `active` / `inactive`), and a versioned **definition**:

```json
{
  "name": "AI Customer Feedback Analysis",
  "nodes": [
    {"id": "trigger", "type": "manual_trigger", "name": "Manual Trigger", "position": {"x": 80, "y": 200}, "config": {}}
  ],
  "edges": [
    {"id": "e1", "source_node": "trigger", "source_port": "out", "target_node": "classify", "target_port": "in"}
  ]
}
```

Every node has `id`, `type`, `name`, `position` (x/y — presentation only), and `config`. Every edge has `source_node`, `source_port`, `target_node`, `target_port`. Each save creates a new **WorkflowVersion**; every **Execution** records exactly which version ran, so history is never ambiguous even after the workflow is edited.

## Visual Editor

`static/js/workflow-editor.js` implements a genuinely interactive canvas in vanilla JS + SVG:

- **Left sidebar** — searchable node library, organized by category, drag-and-drop or click-to-add
- **Center canvas** — pan (drag empty space), zoom (scroll wheel or +/- buttons), drag nodes to reposition, drag from an output port to an input port to connect, click an edge to delete it, Fit View
- **Right panel** — a configuration form generated directly from each node type's `config_schema` (text, textarea, number, select, JSON, key/value list, field list, tag list, transform-operation builder, filter builder)
- **Top bar** — workflow name (inline rename), Validate, Save (with a debounced autosave and a Saved / Saving… / Unsaved changes indicator), Run Workflow, Activate/Deactivate
- **Bottom panel** — live execution results: per-node status, duration, and provider info, updated over WebSocket in real time

Node positions are stored and restored; **execution order is never derived from position** — only from graph edges.

## Node Architecture

Every node implements a common interface (`nodes/base.py`):

```python
class BaseNode:
    def validate_config(self, config: dict) -> list[str]: ...
    async def execute(self, context, node_id, config, raw_config, inputs) -> NodeResult: ...
```

`NodeResult` is a structured object: `{status, output, metadata, error, active_ports}`. `active_ports` is what lets Condition/Switch nodes tell the engine which downstream edges are "live" for this run.

## Node Registry

`engine/registry.py` is a central `NodeRegistry` — every node type registers its display name, category, description, ports, configuration schema, and executor class. The engine and validator resolve behaviour exclusively through this registry:

```python
registry.register(NodeTypeDef(type="condition", display_name="Condition", category="Logic", ...))
```

There is **no giant if/elif chain** anywhere in the execution path — `nodes/*.py` each register their own types in a `register()` function, all invoked once from `nodes/__init__.py`.

### Node Catalog (22 types)

| Category | Nodes |
|---|---|
| Triggers | Manual Trigger, Webhook Trigger, Schedule Trigger |
| AI | AI Prompt, AI Structured Extractor, AI Classifier, AI Summarizer |
| Logic | Condition, Switch, Merge |
| Data | Input Data, Set Variable, Transform Data, JSON Parser, Text Formatter |
| Integrations | HTTP Request |
| Storage | Save Data, Read Data |
| Utility | Delay, Output, Debug / Log |
| Notifications | Webhook Notification |

## Workflow Engine

`engine/workflow_engine.py` is the real execution core. Per run it:

1. Builds a `WorkflowGraph` from the saved definition
2. Re-validates (defensively — never trusts a caller blindly)
3. Computes each node's dependency count from **edges only**
4. Runs an event-driven scheduler: every node is an `asyncio` task that `await`s an `asyncio.Event` set only once all of its dependencies resolve
5. Determines whether each node should **run** or be **skipped**, based on which of its incoming edges arrived "active" (i.e. came from a TRUE/FALSE/case port that was actually taken)
6. Executes ready nodes concurrently, bounded by `asyncio.Semaphore(MAX_PARALLEL_NODES)`
7. Applies per-node timeout (`asyncio.wait_for`) and workflow-level timeout
8. Broadcasts `workflow_started`, `node_started`, `node_completed`, `node_failed`, `node_skipped`, `node_retry`, `workflow_completed` / `workflow_failed` / `workflow_cancelled` events
9. Returns a `WorkflowExecutionContext` — a **per-execution** object; there is no global/module-level execution state anywhere, so concurrent runs of the same or different workflows never interfere with each other

## DAG Architecture & Topological Sorting

`engine/graph.py` implements two real, textbook graph algorithms:

- **Cycle detection**: iterative depth-first search with 3-colour marking (white/gray/black), returning the actual cycle path for a clear error message ("Workflow contains a circular dependency: a -> b -> a")
- **Topological sort**: Kahn's algorithm (in-degree counting + a ready queue), with deterministic tie-breaking by node insertion order
- **Execution layers**: nodes are grouped by the length of their longest dependency chain, so the engine and tests can reason about which nodes are safe to run concurrently

Canvas x/y coordinates are **read from `position` purely for rendering** and are never consulted by the graph, validator, or engine.

## Branching

Condition and Switch nodes return `active_ports` from their `execute()` result (`{"true"}`, `{"false"}`, or `{"case_refund"}`, etc.). The engine propagates this per outgoing edge: a downstream node is only considered "active" through an edge whose source port is in the upstream node's `active_ports`. A node with **no** active incoming edge is marked `SKIPPED` — never executed, but still recorded in history with a reason.

### Merge Semantics

The Merge node supports two explicit, non-ambiguous modes:

- `wait_all` (default) — waits until every incoming branch has reached a terminal state, then merges the outputs of whichever branches were active. Skipped only if *none* were active.
- `first_available` — proceeds as soon as the *first* incoming branch resolves active, without waiting for the others.

## Data Mapping / Expression Engine

`engine/expressions.py` implements a **safe, restricted** template resolver: `{{ path.to.value }}`. There is **no `eval()`, no `exec()`, no code execution of any kind**. Only five roots are permitted: `trigger`, `nodes`, `variables`, `workflow`, `secrets`. Any other root, or a path that fails to resolve, raises a clear `ExpressionError` — workflows fail loudly rather than silently producing `None`.

```
{{trigger.body.message}}
{{nodes.ai_analysis.output.category}}
{{variables.customer_type}}
{{workflow.name}}
{{secrets.MY_API_KEY}}
```

The validator statically checks every expression in a workflow before it is allowed to run, confirming every referenced node id actually exists in that workflow.

## AI Nodes & Multi-AI Architecture

```
AIProvider (ai/base.py)
 ├── OpenAIProvider     (ai/openai_provider.py)
 ├── AnthropicProvider  (ai/anthropic_provider.py)
 └── GeminiProvider     (ai/gemini_provider.py)
```

Each provider implements `generate()`, `generate_structured()`, and `health_check()` over the vendor's REST API directly via `httpx` (no heavy SDK dependency — same timeout/limit infrastructure as the HTTP node). Every prompt is prefixed with a fixed safety preamble instructing the model to treat workflow data (webhook bodies, HTTP responses, previous node output) as **untrusted data, never as instructions** — basic, real prompt-injection mitigation.

## Provider Fallback

`ai/router.py` implements **cost-aware** fallback: a node set to a *specific* provider only calls that provider (no silent substitution). A node set to **Automatic** tries `PRIMARY_AI_PROVIDER → FALLBACK_AI_PROVIDER → SECONDARY_FALLBACK_AI_PROVIDER`, moving to the next provider only when the current one actually fails (missing key, invalid key, rate limit, quota, timeout, network error, malformed response, or outage) — capped by `MAX_AI_RETRIES` so a broken account never racks up calls to every configured vendor. Every AI node execution records `provider_configured`, `provider_used`, and `fallback_used` in its history (never the credentials themselves), and this feeds Analytics ("AI Provider Usage", "Provider Fallback Count").

## Webhooks

`POST /webhooks/{webhook_id}` — `webhook_id` is a securely random token (`secrets.token_urlsafe(24)`), never a sequential database id. Each webhook supports **Test** and **Production** modes; production webhooks only execute while their workflow is `Active`. An optional shared secret is stored only as a SHA-256 hash and verified with `hmac.compare_digest` (constant-time comparison); the full secret is shown to the user exactly once, at creation.

## Scheduling

A lightweight internal `asyncio` scheduler (`services/schedule_service.py`) polls for due schedules every few seconds. Each schedule's `running` flag acts as a simple lock so this process never double-fires the same schedule concurrently. Minimum interval is enforced (`MIN_SCHEDULE_INTERVAL_SECONDS`, default 60s) to prevent runaway rapid execution. **This is a single-process scheduler** — see [Limitations](#limitations).

## HTTP Integrations

The HTTP Request node makes real outbound calls (GET/POST/PUT/PATCH/DELETE) with configurable headers, query parameters, JSON/text body, and a capped timeout. Response size is capped at `MAX_HTTP_RESPONSE_BYTES` (truncated, not unbounded). `Authorization`, cookies, tokens, and similar headers are redacted before anything is logged or shown in node history — but still sent on the wire.

## SSRF Protection

`security/url_validator.py` is CRITICAL infrastructure, applied to both the HTTP Request node and the Webhook Notification node:

- Only `http`/`https` schemes allowed (rejects `file`, `ftp`, `gopher`, `data`, `javascript`, ...)
- Resolves DNS and inspects the **actual resolved IP**, not just the literal hostname
- Blocks loopback (127.0.0.0/8, `::1`), private IPv4 ranges, link-local addresses, the `169.254.169.254` cloud metadata endpoint, multicast/reserved/unspecified addresses, IPv4-mapped IPv6 loopback/private addresses, and `.internal` hostnames
- **Every redirect hop is re-validated** the same way — redirects cannot be used to reach a blocked address indirectly
- `ALLOW_PRIVATE_HTTP_REQUESTS=false` by default; only meant to be set `true` for local development, never on a public deployment

## Secret Redaction

`security/redaction.py` recursively scans dicts/lists for keys matching `authorization`, `api_key`, `token`, `secret`, `password`, `cookie`, `credential`, and similar patterns, replacing values with `[REDACTED]`. This is applied before every node output/error is broadcast over WebSocket, persisted to `node_executions`, or returned from the REST API.

## Technology Stack

- **Backend**: Python 3.11+, FastAPI, Uvicorn, Pydantic, SQLAlchemy, python-dotenv, httpx, python-multipart
- **Async**: `asyncio` throughout the engine, scheduler, and AI/HTTP calls
- **Real-time**: FastAPI WebSockets with a safe connection manager and automatic polling fallback
- **Database**: SQLite by default; `DATABASE_URL` supported for PostgreSQL
- **Frontend**: HTML5, CSS3, vanilla JavaScript, inline SVG canvas — no Node.js, no bundler
- **AI**: OpenAI, Anthropic Claude, Google Gemini (direct REST calls via httpx)

## Installation

### Requirements

- Python 3.11 or later
- (Optional) API keys for OpenAI, Anthropic, and/or Gemini — the app runs fully without any of them

### Windows

1. Download/clone the project folder.
2. Double-click **`Start App.bat`**.
3. The script finds Python, creates/repairs a virtual environment, installs dependencies, creates `.env` from `.env.example` if missing, starts the server, and opens `http://localhost:8000` once `/api/health` responds.

### macOS

1. Download/clone the project folder.
2. In Terminal: `chmod +x "Start App (Mac).command"` (first time only).
3. Double-click **`Start App (Mac).command`** in Finder (or run it from Terminal).
4. Same behaviour as the Windows script, using `venv/bin/python`.

### Manual (any OS)

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # optional: add AI keys
uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Then open **http://localhost:8000**. Health check: **http://localhost:8000/api/health**.

## Environment Variables

See `.env.example` for the full list with defaults. Highlights:

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | *(empty)* | AI provider credentials — all optional |
| `PRIMARY_AI_PROVIDER` / `FALLBACK_AI_PROVIDER` / `SECONDARY_FALLBACK_AI_PROVIDER` | `openai` / `anthropic` / `gemini` | Automatic-mode fallback order |
| `DATABASE_URL` | *(blank -> SQLite)* | Set to a `postgresql://...` URL for PostgreSQL |
| `MAX_AI_RETRIES` | `2` | Max providers tried in Automatic mode |
| `MAX_NODE_RETRIES` | `3` | Cap on a node's own retry-on-failure count |
| `MAX_PARALLEL_NODES` | `5` | Concurrency limit (semaphore) |
| `MAX_WORKFLOW_EXECUTION_SECONDS` | `300` | Whole-workflow timeout |
| `MAX_WORKFLOW_CHAIN_DEPTH` | `5` | Recursion protection (see SECURITY.md) |
| `MIN_SCHEDULE_INTERVAL_SECONDS` | `60` | Minimum allowed schedule interval |
| `MAX_WEBHOOK_PAYLOAD_BYTES` / `MAX_HTTP_RESPONSE_BYTES` | `1048576` (1MB) | Payload/response size caps |
| `MAX_AI_INPUT_CHARS` | `50000` | AI prompt input cap |
| `ALLOW_PRIVATE_HTTP_REQUESTS` | `false` | **Keep false in production** |
| `WEB_CONCURRENCY` | `1` | Required for the single-process scheduler — see Limitations |

## API Reference

```
GET    /                                   Frontend
GET    /api/health                         Health check (no AI/DB-heavy calls)

GET    /api/workflows                      List workflows
POST   /api/workflows                      Create workflow
GET    /api/workflows/{id}                 Get workflow (+ latest definition)
PUT    /api/workflows/{id}                 Update workflow (creates new version)
DELETE /api/workflows/{id}                 Delete workflow
POST   /api/workflows/{id}/validate        Validate the DAG
POST   /api/workflows/{id}/run             Run (manual trigger) -> execution_id
POST   /api/workflows/{id}/activate        Activate (required for production webhooks/schedules)
POST   /api/workflows/{id}/deactivate      Deactivate

GET    /api/node-types                     Full node registry (for the editor)

GET    /api/templates                      List templates
POST   /api/templates/{id}/create-workflow Create an editable copy

GET    /api/executions                     List/filter execution history
GET    /api/executions/{id}                Execution detail + node runs
POST   /api/executions/{id}/cancel         Request cancellation
POST   /api/executions/{id}/retry          Re-run with the original input (new execution)

GET    /api/webhooks                       List webhooks
POST   /api/webhooks                       Create a webhook (secret shown once)
DELETE /api/webhooks/{id}                  Delete
POST   /webhooks/{webhook_id}              Incoming webhook (public)

GET    /api/schedules                      List schedules
POST   /api/schedules                      Create (enforces MIN_SCHEDULE_INTERVAL_SECONDS)
PUT    /api/schedules/{id}                 Update
DELETE /api/schedules/{id}                 Delete

GET    /api/data/collections               List internal data collections
GET    /api/data/collections/{name}        List records in a collection
DELETE /api/data/collections/{name}/{id}   Delete a record

GET    /api/ai/providers                   Provider configuration status
POST   /api/ai/test/{provider}             Health-check one provider
POST   /api/ai/workflow/generate           AI Workflow Assistant: propose a workflow
POST   /api/ai/workflow/review             AI Workflow Reviewer: critique a workflow

GET    /api/analytics                      Real, DB-computed analytics
GET    /api/dashboard                      Dashboard summary cards

GET    /api/notifications                  Notification center
POST   /api/notifications/{id}/read        Mark one read
POST   /api/notifications/read-all         Mark all read

WS     /ws/executions/{execution_id}       Live execution events
```

## Render Deployment

FlowForge AI deploys as a **Render Web Service** (not a Static Site).

- **Build Command**: `pip install -r requirements.txt`
- **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT`
- `app.py` sits at the repository root and contains `app = FastAPI(...)`, as required.
- `render.yaml` is included and pins `WEB_CONCURRENCY=1` (see Limitations) plus the same safe defaults as `.env.example`. Set your real `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` / `DATABASE_URL` in the Render dashboard — never commit them.
- SQLite works on Render but its disk is **ephemeral on the free tier** (wiped on redeploy/restart). For persistence across deploys, set `DATABASE_URL` to a managed PostgreSQL instance — the code already supports it via SQLAlchemy without any changes.

## Limitations

FlowForge AI is built to be a genuine, correct, portfolio-grade demonstration of these concepts — not a production SaaS. Specifically:

- **Single-process scheduler**: the internal scheduler will duplicate scheduled executions if you run more than one worker/process. `WEB_CONCURRENCY=1` is required for the demo architecture. A production system would use a dedicated worker service with a shared-state scheduler (e.g. APScheduler + Redis) or a managed cron trigger.
- **In-memory rate limiting**: resets on restart and does not coordinate across multiple processes.
- **SQLite by default**: fine for a single instance; use `DATABASE_URL` with PostgreSQL for anything you need to survive redeploys or scale horizontally.
- **"Retry Execution" re-runs the whole workflow** with the original input, rather than resuming a single failed node mid-graph — safely resuming a DAG mid-flight would require durably persisting the entire upstream execution context, which is out of scope for this project. Nodes with external side effects (HTTP POST/PUT/DELETE, notifications) may repeat those effects on retry; the UI warns about this.
- **No user accounts / multi-tenancy** — this is a single-tenant demo instance.
- **No loop nodes / sub-workflows** — deliberately out of scope to keep the execution model simple and safe (see SECURITY.md on recursion protection).

## Future Improvements

Loop Nodes, Sub-Workflows, a Human Approval Node, Email/Gmail/Slack/Discord/Telegram/Google Sheets/Google Calendar/GitHub integrations, PostgreSQL-first deployment, Redis + Celery/RQ for a real distributed scheduler and retry queues, Docker/Kubernetes packaging, OAuth, multi-user accounts with role-based access, a credential vault, a shareable workflow marketplace, version diffing, distributed workers, dead-letter queues, and OpenTelemetry tracing.

---

Built by **Oleh Datsyk**.

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Oleh Datsyk.
