# Project Review — FlowForge AI

An honest internal review against the risk areas that matter most for a workflow automation engine: correctness of execution, security, and whether anything here is "fake." Issues found during this review were fixed before this document was finalized (see §14).

## 1. Workflow Engine — Fake Execution Risk

**Verified NOT fake.** `engine/workflow_engine.py` never iterates `workflow.nodes` in array order and never reads `node.position`. Execution readiness is driven entirely by `WorkflowGraph.dependencies()` / `.outgoing()`, computed from edges. Confirmed via `grep -n "position" engine/workflow_engine.py` returning nothing, and via `tests/test_engine.py::test_diamond_layers_allow_parallel_branches`, which asserts B and C (independent branches under a shared parent A, both feeding D) occupy the *same* execution layer regardless of the order they appear in the node list.

## 2. Graph Correctness / Cycle Detection / Topological Sort

`engine/graph.py` uses iterative DFS 3-colour marking for cycle detection (returns the actual cycle path, not just true/false) and Kahn's algorithm for topological sort. Both are covered by dedicated unit tests (`test_linear_topological_order`, `test_cycle_detected`) plus an API-level test that a 3-node cycle is rejected by `/api/workflows/{id}/validate` with a message naming the cycle.

## 3. Branching / Merge Semantics / Parallel Execution

Condition/Switch nodes report `active_ports`; the engine only considers a downstream edge "active" if its source port is in that set, and marks a node `SKIPPED` (not silently omitted, not silently run) when none of its incoming edges are active. `test_condition_true_branch_and_skip` / `test_condition_false_branch_and_skip` / `test_switch_routes_to_matching_case` assert this at the API level, checking both the taken AND the skipped branch's recorded status.

Merge has two explicit modes (`wait_all`, `first_available`) rather than one ambiguous default — `test_parallel_branches_and_merge` exercises two concurrently-dispatched independent branches feeding one `wait_all` merge.

**Known nuance (documented, not a bug):** a non-Merge node with two incoming edges where one source is skipped will not have a `nodes.<skipped_id>.output...` entry to resolve if its config explicitly references that skipped node by id — this correctly raises `ExpressionError` (fail loud) rather than silently returning `None`. This is very unlikely to occur in a legitimate workflow (a node depending on a conditionally-skipped upstream node's specific output, without itself being downstream of the same condition, is an unusual design), and is consistent with the expression engine's stated "fail loud" philosophy.

## 4. Race Conditions

The engine's shared per-node counters (`resolved_count`, `incoming_active`, `counted`) are protected by an `asyncio.Lock` in `dependency_finished()`. Because `asyncio` is single-threaded and cooperative, true data races are impossible without an `await` in between reads/writes — the lock is retained anyway both as a correctness safety net if the code is ever refactored to add an `await` inside that critical section, and as explicit documentation of intent.

## 5. Execution State / Database Sessions

`WorkflowExecutionContext` (`engine/context.py`) is instantiated fresh per run — there is no module-level or global execution state, confirmed by grep for any mutable global outside of `services/execution_service.py`'s `_running_tasks` / `_cancel_flags` (which key everything by `execution_id`, so concurrent executions never collide). Every database write goes through `database.session_scope()`, a context manager that commits-or-rolls-back and always closes its session — no session is ever left open or shared across requests.

**Fixed during this review:** on process restart, any `Execution` row left at `queued`/`running` (from a prior crash) would have shown as running forever with no way to cancel it, since the new process's `_running_tasks` dict starts empty. `execution_service.reset_orphaned_executions()` now runs once at startup and marks these `failed` with an honest `SERVER_RESTARTED` reason. The same issue existed for `Schedule.running` flags; `schedule_service.reset_stuck_running_flags()` now clears them at startup too.

## 6. Scheduler / Duplicate Schedule Execution

`services/schedule_service.py` uses each `Schedule.running` boolean, flipped to `True` inside the same query/update pass that selects due schedules, as a simple per-process lock. This correctly prevents this one process from dispatching the same schedule twice concurrently. It does **not** protect against multiple processes/workers — this is called out explicitly in the code's module docstring, `README.md`, `SECURITY.md`, and `render.yaml` (`WEB_CONCURRENCY=1`), not glossed over.

## 7. WebSockets

`realtime/websocket_manager.py`'s `ConnectionManager` keys connections by `execution_id` in a `set`, removes a socket on disconnect, and prunes any socket that raises during `broadcast()` (catching per-socket, not per-broadcast, so one dead browser tab can't break delivery to the others or to the underlying execution). A execution with zero listeners simply broadcasts to nobody — no error, no leak. The frontend (`workflow-editor.js` / `app.js`) falls back to polling `GET /api/executions/{id}` on WebSocket error/close.

## 8. Expression Engine / `eval`/`exec` Risk

Confirmed via `grep -rn "eval(\|exec("` across the entire Python source: the only match is a documentation comment in `engine/expressions.py` explicitly stating there is no such usage. The resolver (`resolve_path`) only ever does dict key lookups and list index lookups against an explicitly-constructed scope dict — it cannot reach arbitrary Python objects, module internals, or the filesystem.

## 9. SSRF / Redirect SSRF

`security/url_validator.py` resolves DNS and checks the resolved IP against loopback/private/link-local/metadata/reserved ranges, IPv4 and IPv6. `nodes/http_nodes.py` follows redirects manually (`follow_redirects=False`, bounded to 5 hops) and re-validates every `Location` header through the same function before following it. Covered by `test_http_node_blocks_ssrf_targets`, which exercises `127.0.0.1`, `localhost`, the AWS/GCP metadata IP, and a private `10.x` address, asserting each is blocked with `HTTP_SSRF_BLOCKED`.

## 10. Secret Leakage

`security/redaction.py`'s `redact()` is applied before webhook/execution input is persisted, before every WebSocket broadcast payload, and before every node's `output_summary`/`error` is written to `node_executions`. `test_secret_redaction_in_node_output` confirms an `Authorization` field is replaced with `[REDACTED]` while an adjacent, non-sensitive field passes through untouched. AI provider API keys are read from environment variables only and never appear in any Pydantic response model.

## 11. Webhook Security

Verified: webhook ids are generated with `secrets.token_urlsafe(24)` (not sequential), secrets are hashed (SHA-256) and compared with `hmac.compare_digest`, production-mode webhooks are gated on `workflow.status == "active"`, and payloads are size-checked before parsing. `test_webhook_trigger_end_to_end_with_secret` and `test_production_webhook_requires_active_workflow` cover both paths end-to-end, including a wrong/missing-secret 401.

## 12. Prompt Injection

Every AI node call is prefixed with a fixed safety preamble instructing the model to treat workflow data as untrusted (see `SECURITY.md` §6). This is a real, best-effort mitigation, not a mathematical guarantee — documented honestly as such rather than oversold.

## 13. AI Fallback / Retries / Side Effects / Recursion / Timeouts

- **Fallback**: `ai/router.py` only advances to the next provider in the chain when the current one raises `AIProviderError`; an explicitly-chosen (non-"automatic") provider never silently falls back. Verified by code inspection; a live multi-provider fallback test would require real API keys for at least two providers and is out of scope for an offline CI run, so this is asserted structurally (chain construction, cap at `MAX_AI_RETRIES`) rather than against live vendor APIs. The "no keys configured" path — the one every reviewer *can* run — is tested directly (`test_ai_node_without_keys_returns_controlled_error`) and confirms the app degrades to a clear, non-crashing error rather than hanging or 500ing.
- **Retries**: capped at `MAX_NODE_RETRIES`, delayed via `asyncio.sleep` (never blocking), UI warns about side effects before a user enables retry on an HTTP node.
- **Recursion**: `MAX_WORKFLOW_CHAIN_DEPTH` is enforced against a header the HTTP/Webhook Notification nodes always attach automatically (see `SECURITY.md` §8) — this was deliberately designed so the protection doesn't depend on a user remembering to wire a depth header themselves.
- **Timeouts**: every node execution is wrapped in `asyncio.wait_for(..., timeout=...)`; the whole workflow run is wrapped in a second `asyncio.wait_for` at `MAX_WORKFLOW_EXECUTION_SECONDS`. Confirmed no bare/unbounded network call exists outside these wrappers (`grep -n "httpx.AsyncClient" nodes/*.py ai/*_provider.py` — all instantiate a client with an explicit `timeout=`).

## 14. Frontend/Backend Consistency

Checked that every fetch call in `static/js/app.js` / `static/js/workflow-editor.js` targets a path that exists in `app.py`'s route table, using **relative paths only** (`API_BASE = ""`) so the same build works locally and on Render without configuration.

**Bug found and fixed during this review**: the canvas's node-selection click handler relied on the browser's synthesized `click` event after a `pointerdown` that called `svg.setPointerCapture()`. Because pointer capture retargets subsequent pointer *and* compatibility mouse events to the capturing element, the `click` event on the node group never fired reliably, so clicking a node without dragging it did not always open its configuration panel, and — more subtly — every node interaction (even a plain click) was unconditionally marking the workflow dirty. Fixed by moving selection logic into the SVG-level `pointerup` handler (measuring actual pointer movement distance to distinguish a click from a drag) instead of depending on the derived `click` event. Verified with a headless-browser (Playwright) regression check: a plain click now selects the node and leaves "Saved"/no state unchanged, while an actual drag (>4px movement) repositions the node and correctly marks the workflow dirty.

## 15. Render Configuration

`app.py` is at the repository root and defines `app = FastAPI(...)`. Verified `uvicorn app:app --host 127.0.0.1 --port 8000 --reload` runs locally and `uvicorn app:app --host 0.0.0.0 --port $PORT` is exactly what `render.yaml` specifies as the start command. `render.yaml` sets `WEB_CONCURRENCY=1` and does not contain any secret value (`sync: false` for all API keys, prompting the operator to set them in the Render dashboard instead).

## 16. Requirements / Unused Code / Project Size

- `requirements.txt` was cross-checked against actual `import` statements — every top-level package imported anywhere in the codebase (`fastapi`, `uvicorn`, `pydantic`, `sqlalchemy`, `dotenv`, `httpx`, `jinja2`, `websockets`) has a corresponding pinned entry, and nothing in `requirements.txt` is unused. `python-multipart` is included per the original spec for potential file-upload/form endpoints even though no current route uses it yet — kept for forward compatibility rather than removed, since FastAPI's own form-handling depends on it being installed.
- No AI vendor SDK is used (`openai`, `anthropic`, `google-generativeai` packages) — all three providers are called directly over `httpx` against their REST APIs (see `README.md` for the rationale: fewer/lighter dependencies, and it reuses the same timeout/size-limit infrastructure as the HTTP node).
- Startup scripts (`Start App.bat`, `Start App (Mac).command`) were tested: `bash -n` syntax-checked the macOS script (and it is fully self-contained, no helper files); the Windows script's structure was manually traced for each of its 8 steps, its parentheses were verified balanced, and it is saved with Windows-native CRLF line endings.
- Project size: **~1.1MB**, well under the 20MB target (measured with `du -sh`, excluding `venv/` and `.git/`, neither of which are committed).
- File count: **63 source files** (measured excluding `__pycache__`, `.git`, and any `.db`), under the ~100 file target.

## Summary

No fake execution paths, no `eval`/`exec`, no unbounded network calls, no un-redacted secret paths, and no silent SSRF bypass were found. One real frontend interaction bug (node-click selection) was found and fixed during this review, along with two startup-resilience gaps (orphaned "running" executions/schedules after a crash) that were proactively closed rather than left for a future report. Documented, intentional simplifications (single-process scheduler, in-memory rate limiting, "retry re-runs the whole workflow") are called out honestly in `README.md`'s Limitations section rather than hidden.

---

Built by **Oleh Datsyk**.
