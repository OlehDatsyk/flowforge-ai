/* =============================================================================
   FlowForge AI - Application shell: API client, router, and page renderers
   for every page except the visual workflow editor (see workflow-editor.js).
   Vanilla JS, no framework, no build step.
   ============================================================================= */

const API_BASE = ""; // relative paths only

const API = {
    async _req(method, path, body) {
        const opts = { method, headers: {} };
        if (body !== undefined) {
            opts.headers["Content-Type"] = "application/json";
            opts.body = JSON.stringify(body);
        }
        const res = await fetch(API_BASE + path, opts);
        let data = null;
        try { data = await res.json(); } catch (e) { data = null; }
        if (!res.ok) {
            const msg = (data && (data.detail || (data.error && data.error.message) || data.error)) || `Request failed (${res.status})`;
            throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
        }
        return data;
    },
    get(path) { return this._req("GET", path); },
    post(path, body) { return this._req("POST", path, body === undefined ? {} : body); },
    put(path, body) { return this._req("PUT", path, body); },
    del(path) { return this._req("DELETE", path); },
};

/* ---------------------------------------------------------------------------
   Toasts
   --------------------------------------------------------------------------- */
function toast(message, type = "info") {
    const container = document.getElementById("toast-container");
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => el.remove(), 4200);
}

/* ---------------------------------------------------------------------------
   Theme
   --------------------------------------------------------------------------- */
function initTheme() {
    const saved = localStorage.getItem("flowforge-theme") || "dark";
    document.documentElement.setAttribute("data-theme", saved);
    document.getElementById("theme-toggle").addEventListener("click", () => {
        const cur = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", cur);
        localStorage.setItem("flowforge-theme", cur);
    });
    document.getElementById("sidebar-toggle").addEventListener("click", () => {
        document.body.classList.toggle("sidebar-collapsed");
    });
}

/* ---------------------------------------------------------------------------
   Notifications
   --------------------------------------------------------------------------- */
let notifPanelOpen = false;
async function refreshNotifBadge() {
    try {
        const unread = await API.get("/api/notifications?unread_only=true");
        const badge = document.getElementById("notif-badge");
        if (unread.length > 0) {
            badge.hidden = false;
            badge.textContent = unread.length > 9 ? "9+" : unread.length;
        } else {
            badge.hidden = true;
        }
    } catch (e) { /* non-fatal */ }
}

async function toggleNotifPanel() {
    let existing = document.getElementById("notif-panel");
    if (existing) { existing.remove(); notifPanelOpen = false; return; }
    const tpl = document.getElementById("tpl-notifications-panel");
    document.body.appendChild(tpl.content.cloneNode(true));
    notifPanelOpen = true;
    const list = document.getElementById("notif-list");
    list.innerHTML = `<div class="config-empty">Loading&hellip;</div>`;
    try {
        const items = await API.get("/api/notifications");
        if (items.length === 0) {
            list.innerHTML = `<div class="config-empty">No notifications yet.</div>`;
        } else {
            list.innerHTML = items.map(n => `
                <div class="notif-item ${n.read ? "" : "unread"}" data-id="${n.id}">
                    <div>${escapeHtml(n.message)}</div>
                    <div class="notif-time">${timeAgo(n.created_at)} &middot; ${n.type}</div>
                </div>`).join("");
            list.querySelectorAll(".notif-item").forEach(el => {
                el.addEventListener("click", async () => {
                    await API.post(`/api/notifications/${el.dataset.id}/read`);
                    el.classList.remove("unread");
                    refreshNotifBadge();
                });
            });
        }
    } catch (e) {
        list.innerHTML = `<div class="config-empty">Could not load notifications.</div>`;
    }
    document.getElementById("notif-mark-all").addEventListener("click", async () => {
        await API.post("/api/notifications/read-all");
        toggleNotifPanel();
        refreshNotifBadge();
    });
    setTimeout(() => {
        document.addEventListener("click", function closeOnOutside(e) {
            const panel = document.getElementById("notif-panel");
            if (panel && !panel.contains(e.target) && e.target.id !== "notif-btn") {
                panel.remove();
                notifPanelOpen = false;
                document.removeEventListener("click", closeOnOutside);
            }
        });
    }, 10);
}

/* ---------------------------------------------------------------------------
   Helpers
   --------------------------------------------------------------------------- */
function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function timeAgo(iso) {
    if (!iso) return "";
    const d = new Date(iso + (iso.endsWith("Z") ? "" : "Z"));
    const secs = Math.floor((Date.now() - d.getTime()) / 1000);
    if (secs < 5) return "just now";
    if (secs < 60) return `${secs}s ago`;
    if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
    if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`;
    return `${Math.floor(secs / 86400)}d ago`;
}
function fmtDuration(ms) {
    if (ms === null || ms === undefined) return "-";
    if (ms < 1000) return `${ms}ms`;
    return `${(ms / 1000).toFixed(2)}s`;
}
function statusPill(status) {
    const map = {
        success: "pill-success", failed: "pill-danger", partially_failed: "pill-warning",
        running: "pill-accent", queued: "pill-accent", cancelled: "pill-muted", skipped: "pill-muted",
        active: "pill-success", draft: "pill-muted", inactive: "pill-warning",
    };
    const cls = map[status] || "pill-muted";
    return `<span class="pill ${cls}">${escapeHtml((status || "").replace(/_/g, " "))}</span>`;
}
function jsonView(obj) {
    return `<div class="json-view">${escapeHtml(JSON.stringify(obj ?? {}, null, 2))}</div>`;
}
function modal({ title, bodyHtml, footerHtml, onMount }) {
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.innerHTML = `
        <div class="modal">
            <div class="modal-header"><h3>${escapeHtml(title)}</h3><button class="icon-btn" data-close>&times;</button></div>
            <div class="modal-body">${bodyHtml}</div>
            <div class="modal-footer">${footerHtml || ""}</div>
        </div>`;
    document.body.appendChild(overlay);
    overlay.addEventListener("click", (e) => { if (e.target === overlay || e.target.dataset.close !== undefined) overlay.remove(); });
    if (onMount) onMount(overlay);
    return overlay;
}

/* ---------------------------------------------------------------------------
   Router
   --------------------------------------------------------------------------- */
const routes = {
    dashboard: renderDashboard,
    workflows: renderWorkflows,
    workflow: renderWorkflowEditorPage, // #/workflow/:id  (defined in workflow-editor.js)
    templates: renderTemplates,
    executions: renderExecutions,
    execution: renderExecutionDetail, // #/execution/:id
    webhooks: renderWebhooks,
    schedules: renderSchedules,
    data: renderDataStore,
    assistant: renderAssistant,
    analytics: renderAnalytics,
    providers: renderProviders,
    settings: renderSettings,
};

async function route() {
    const hash = location.hash.replace(/^#\/?/, "");
    const parts = hash.split("/").filter(Boolean);
    const page = parts[0] || "dashboard";
    const param = parts[1];

    document.querySelectorAll(".nav-item").forEach(el => {
        el.classList.toggle("active", el.dataset.route === page);
    });

    const content = document.getElementById("content");
    const handler = routes[page];
    if (!handler) {
        content.className = "content";
        content.innerHTML = `<div class="empty-state"><h3>Page not found</h3></div>`;
        return;
    }
    content.className = page === "workflow" ? "content no-pad" : "content";
    try {
        await handler(content, param);
    } catch (e) {
        content.innerHTML = `<div class="empty-state"><h3>Something went wrong</h3><p>${escapeHtml(e.message)}</p></div>`;
    }
}

window.addEventListener("hashchange", route);
window.addEventListener("DOMContentLoaded", () => {
    initTheme();
    document.getElementById("notif-btn").addEventListener("click", toggleNotifPanel);
    refreshNotifBadge();
    setInterval(refreshNotifBadge, 20000);
    route();
});

/* ---------------------------------------------------------------------------
   Dashboard
   --------------------------------------------------------------------------- */
async function renderDashboard(content) {
    content.innerHTML = `<div class="loading-splash">Loading dashboard&hellip;</div>`;
    const [summary, executions] = await Promise.all([
        API.get("/api/dashboard"),
        API.get("/api/executions?limit=8"),
    ]);
    const cards = [
        ["Total Workflows", summary.total_workflows, ""],
        ["Active Workflows", summary.active_workflows, ""],
        ["Executions Today", summary.executions_today, ""],
        ["Success Rate", summary.success_rate + "%", ""],
        ["Failed Executions", summary.failed_executions, ""],
        ["Active Webhooks", summary.active_webhooks, ""],
        ["Scheduled Workflows", summary.scheduled_workflows, ""],
        ["AI Calls", summary.ai_calls, ""],
    ];
    content.innerHTML = `
        <div class="page-header">
            <div><h1>Dashboard</h1><p>Real-time overview of your automation platform.</p></div>
            <div class="page-actions"><a class="btn btn-primary" href="#/workflows">+ New Workflow</a></div>
        </div>
        <div class="grid grid-cols-4" style="margin-bottom:22px;">
            ${cards.map(([label, value]) => `
                <div class="card stat-card"><div class="stat-label">${label}</div><div class="stat-value">${value}</div></div>
            `).join("")}
        </div>
        <div class="card">
            <h3 style="margin-top:0;">Recent Executions</h3>
            ${renderExecutionsTable(executions)}
        </div>
    `;
    wireExecutionRows(content);
}

function renderExecutionsTable(rows) {
    if (!rows.length) return `<div class="config-empty">No executions yet. Run a workflow to see history here.</div>`;
    return `
        <div class="table-wrap"><table>
            <thead><tr><th>Workflow</th><th>Trigger</th><th>Status</th><th>Started</th><th>Duration</th></tr></thead>
            <tbody>
                ${rows.map(e => `
                    <tr class="exec-row" data-id="${e.id}" style="cursor:pointer;">
                        <td>${escapeHtml(e.workflow_name)}</td>
                        <td>${escapeHtml(e.trigger_type)}</td>
                        <td>${statusPill(e.status)}</td>
                        <td>${timeAgo(e.started_at)}</td>
                        <td>${fmtDuration(e.duration_ms)}</td>
                    </tr>`).join("")}
            </tbody>
        </table></div>`;
}
function wireExecutionRows(content) {
    content.querySelectorAll(".exec-row").forEach(row => {
        row.addEventListener("click", () => { location.hash = `#/execution/${row.dataset.id}`; });
    });
}

/* ---------------------------------------------------------------------------
   Workflows
   --------------------------------------------------------------------------- */
async function renderWorkflows(content) {
    content.innerHTML = `<div class="loading-splash">Loading workflows&hellip;</div>`;
    const workflows = await API.get("/api/workflows");
    content.innerHTML = `
        <div class="page-header">
            <div><h1>Workflows</h1><p>Build, validate, and run visual AI workflows.</p></div>
            <div class="page-actions"><button class="btn btn-primary" id="new-wf-btn">+ New Workflow</button></div>
        </div>
        <div class="grid grid-cols-3" id="wf-grid"></div>
    `;
    const grid = document.getElementById("wf-grid");
    if (!workflows.length) {
        grid.innerHTML = `<div class="empty-state" style="grid-column:1/-1;"><h3>No workflows yet</h3><p>Create your first workflow or start from a template.</p></div>`;
    } else {
        grid.innerHTML = workflows.map(w => `
            <div class="workflow-card" data-id="${w.id}">
                <div class="workflow-card-top">
                    <h3>${escapeHtml(w.name)}</h3>
                    ${statusPill(w.status)}
                </div>
                <p>${escapeHtml(w.description || "No description")}</p>
                <div class="workflow-card-meta">
                    <span>${w.definition.nodes.length} nodes</span>&middot;
                    <span>v${w.current_version}</span>
                    ${w.is_demo ? '<span class="pill pill-accent">DEMO</span>' : ""}
                </div>
            </div>
        `).join("");
        grid.querySelectorAll(".workflow-card").forEach(el => {
            el.addEventListener("click", () => { location.hash = `#/workflow/${el.dataset.id}`; });
        });
    }
    document.getElementById("new-wf-btn").addEventListener("click", () => {
        modal({
            title: "New Workflow",
            bodyHtml: `
                <div class="field"><label>Name</label><input type="text" id="new-wf-name" placeholder="My Workflow" /></div>
                <div class="field"><label>Description</label><textarea id="new-wf-desc" placeholder="What does this workflow do?"></textarea></div>
            `,
            footerHtml: `<button class="btn" data-close>Cancel</button><button class="btn btn-primary" id="create-wf-confirm">Create</button>`,
            onMount: (overlay) => {
                overlay.querySelector("#create-wf-confirm").addEventListener("click", async () => {
                    const name = overlay.querySelector("#new-wf-name").value.trim() || "Untitled Workflow";
                    const description = overlay.querySelector("#new-wf-desc").value.trim();
                    const wf = await API.post("/api/workflows", { name, description, definition: { nodes: [], edges: [], variables: {} } });
                    overlay.remove();
                    location.hash = `#/workflow/${wf.id}`;
                });
            },
        });
    });
}

/* ---------------------------------------------------------------------------
   Templates
   --------------------------------------------------------------------------- */
async function renderTemplates(content) {
    content.innerHTML = `<div class="loading-splash">Loading templates&hellip;</div>`;
    const templates = await API.get("/api/templates");
    content.innerHTML = `
        <div class="page-header"><div><h1>Templates</h1><p>Start from a working example, then customize freely -- the original template is never modified.</p></div></div>
        <div class="grid grid-cols-3" id="tpl-grid"></div>
    `;
    const grid = document.getElementById("tpl-grid");
    grid.innerHTML = templates.map(t => `
        <div class="card" style="display:flex;flex-direction:column;gap:10px;">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;">
                <h3 style="margin:0;font-size:14.5px;">${escapeHtml(t.name)}</h3>
                ${t.requires_ai ? '<span class="pill pill-accent">AI</span>' : '<span class="pill pill-muted">No AI</span>'}
            </div>
            <p style="margin:0;color:var(--text-muted);font-size:12.5px;">${escapeHtml(t.description)}</p>
            <button class="btn btn-primary btn-sm use-tpl" data-id="${t.id}" style="align-self:flex-start;">Use Template</button>
        </div>
    `).join("");
    grid.querySelectorAll(".use-tpl").forEach(btn => {
        btn.addEventListener("click", async () => {
            btn.disabled = true;
            try {
                const wf = await API.post(`/api/templates/${btn.dataset.id}/create-workflow`);
                toast("Workflow created from template.", "success");
                location.hash = `#/workflow/${wf.id}`;
            } catch (e) {
                toast(e.message, "error");
                btn.disabled = false;
            }
        });
    });
}

/* ---------------------------------------------------------------------------
   Executions - list
   --------------------------------------------------------------------------- */
async function renderExecutions(content) {
    content.innerHTML = `<div class="loading-splash">Loading executions&hellip;</div>`;
    const [executions, workflows] = await Promise.all([API.get("/api/executions?limit=100"), API.get("/api/workflows")]);
    content.innerHTML = `
        <div class="page-header"><div><h1>Executions</h1><p>Full history of every workflow run, including branches, retries, and failures.</p></div></div>
        <div class="card" style="margin-bottom:14px;display:flex;gap:10px;flex-wrap:wrap;">
            <select id="filter-workflow"><option value="">All Workflows</option>${workflows.map(w => `<option value="${w.id}">${escapeHtml(w.name)}</option>`).join("")}</select>
            <select id="filter-status"><option value="">All Statuses</option>${["queued", "running", "success", "failed", "partially_failed", "cancelled"].map(s => `<option value="${s}">${s}</option>`).join("")}</select>
            <select id="filter-trigger"><option value="">All Triggers</option>${["manual", "webhook", "schedule"].map(s => `<option value="${s}">${s}</option>`).join("")}</select>
        </div>
        <div id="exec-table">${renderExecutionsTable(executions)}</div>
    `;
    wireExecutionRows(content);
    async function applyFilters() {
        const wf = document.getElementById("filter-workflow").value;
        const st = document.getElementById("filter-status").value;
        const tr = document.getElementById("filter-trigger").value;
        const qs = new URLSearchParams();
        if (wf) qs.set("workflow_id", wf);
        if (st) qs.set("status", st);
        if (tr) qs.set("trigger_type", tr);
        qs.set("limit", "100");
        const rows = await API.get(`/api/executions?${qs.toString()}`);
        document.getElementById("exec-table").innerHTML = renderExecutionsTable(rows);
        wireExecutionRows(content);
    }
    ["filter-workflow", "filter-status", "filter-trigger"].forEach(id => document.getElementById(id).addEventListener("change", applyFilters));
}

/* ---------------------------------------------------------------------------
   Execution detail (timeline + live updates)
   --------------------------------------------------------------------------- */
async function renderExecutionDetail(content, executionId) {
    content.innerHTML = `<div class="loading-splash">Loading execution&hellip;</div>`;
    const exec = await API.get(`/api/executions/${executionId}`);
    content.innerHTML = buildExecutionDetailHtml(exec);
    wireExecutionDetailActions(content, exec);

    if (exec.status === "queued" || exec.status === "running") {
        watchExecutionLive(executionId, (updated) => {
            content.innerHTML = buildExecutionDetailHtml(updated);
            wireExecutionDetailActions(content, updated);
        });
    }
}

function buildExecutionDetailHtml(exec) {
    const nodeRows = exec.node_executions || [];
    const timeline = [];
    timeline.push({ time: exec.started_at, label: "Workflow Started", dotClass: "pill-accent" });
    nodeRows.forEach(n => {
        if (n.started_at) timeline.push({ time: n.started_at, label: `${n.node_name || n.node_id} Started`, dotClass: "pill-accent" });
        if (n.finished_at) timeline.push({ time: n.finished_at, label: `${n.node_name || n.node_id} ${n.status}`, dotClass: statusDotClass(n.status) });
    });
    if (exec.finished_at) timeline.push({ time: exec.finished_at, label: `Workflow ${exec.status}`, dotClass: statusDotClass(exec.status) });
    timeline.sort((a, b) => new Date(a.time) - new Date(b.time));

    return `
        <div class="page-header">
            <div>
                <h1>Execution <span style="font-family:var(--mono);font-size:15px;color:var(--text-muted);">${exec.id.slice(0, 10)}</span></h1>
                <p>${escapeHtml(exec.workflow_name)} &middot; triggered by ${escapeHtml(exec.trigger_type)}</p>
            </div>
            <div class="page-actions">
                ${statusPill(exec.status)}
                ${(exec.status === "queued" || exec.status === "running") ? `<button class="btn btn-danger btn-sm" id="cancel-exec-btn">Cancel</button>` : ""}
                <button class="btn btn-sm" id="retry-exec-btn">Retry (New Execution)</button>
                <a class="btn btn-sm" href="#/workflow/${exec.workflow_id}">Open Workflow</a>
            </div>
        </div>
        <div class="grid grid-cols-2" style="align-items:start;">
            <div class="card">
                <h3 style="margin-top:0;">Timeline</h3>
                <div>${timeline.map(t => `
                    <div class="timeline-item">
                        <div class="timeline-time">${t.time ? new Date(t.time.endsWith("Z") ? t.time : t.time + "Z").toLocaleTimeString() : ""}</div>
                        <div class="timeline-dot" style="background:${dotColor(t.dotClass)};"></div>
                        <div>${escapeHtml(t.label)}</div>
                    </div>`).join("")}</div>
                <h3>Node Runs</h3>
                <div class="table-wrap"><table>
                    <thead><tr><th>Node</th><th>Type</th><th>Status</th><th>Duration</th><th>Provider</th></tr></thead>
                    <tbody>${nodeRows.length ? nodeRows.map(n => `
                        <tr class="node-run-row" data-node="${n.node_id}" style="cursor:pointer;">
                            <td>${escapeHtml(n.node_name || n.node_id)}</td>
                            <td>${escapeHtml(n.node_type)}</td>
                            <td>${statusPill(n.status)}</td>
                            <td>${fmtDuration(n.duration_ms)}</td>
                            <td>${n.provider_used ? escapeHtml(n.provider_used) + (n.fallback_used ? " (fallback)" : "") : "-"}</td>
                        </tr>`).join("") : `<tr class="empty-row"><td colspan="5">No node runs yet.</td></tr>`}
                    </tbody>
                </table></div>
            </div>
            <div>
                <div class="card" style="margin-bottom:14px;">
                    <h3 style="margin-top:0;">Input</h3>
                    ${jsonView(exec.input)}
                </div>
                <div class="card" style="margin-bottom:14px;">
                    <h3 style="margin-top:0;">Final Output</h3>
                    ${jsonView(exec.output)}
                </div>
                ${exec.error ? `<div class="card" style="border-color:var(--danger);"><h3 style="margin-top:0;color:var(--danger);">Error</h3>${jsonView(exec.error)}</div>` : ""}
                <div class="card" id="node-detail-card" style="margin-top:14px;">
                    <h3 style="margin-top:0;">Node Data Inspector</h3>
                    <div class="config-empty">Click a node run above to inspect its input/output.</div>
                </div>
            </div>
        </div>
    `;
}
function statusDotClass(s) {
    return { success: "pill-success", failed: "pill-danger", skipped: "pill-muted", cancelled: "pill-muted", running: "pill-accent" }[s] || "pill-accent";
}
function dotColor(pillClass) {
    return { "pill-success": "var(--success)", "pill-danger": "var(--danger)", "pill-muted": "var(--skip)", "pill-accent": "var(--accent)" }[pillClass] || "var(--accent)";
}
function wireExecutionDetailActions(content, exec) {
    const cancelBtn = document.getElementById("cancel-exec-btn");
    if (cancelBtn) cancelBtn.addEventListener("click", async () => {
        try { await API.post(`/api/executions/${exec.id}/cancel`); toast("Cancellation requested.", "warning"); }
        catch (e) { toast(e.message, "error"); }
    });
    const retryBtn = document.getElementById("retry-exec-btn");
    if (retryBtn) retryBtn.addEventListener("click", async () => {
        try {
            const r = await API.post(`/api/executions/${exec.id}/retry`);
            toast(r.warning || "New execution started.", "warning");
            location.hash = `#/execution/${r.execution_id}`;
        } catch (e) { toast(e.message, "error"); }
    });
    content.querySelectorAll(".node-run-row").forEach(row => {
        row.addEventListener("click", () => {
            const n = (exec.node_executions || []).find(x => x.node_id === row.dataset.node);
            const card = document.getElementById("node-detail-card");
            if (!n) return;
            card.innerHTML = `
                <h3 style="margin-top:0;">Node Data Inspector - ${escapeHtml(n.node_name || n.node_id)}</h3>
                <div class="node-detail-section"><h4>Status</h4>${statusPill(n.status)} &nbsp; <span style="color:var(--text-muted);">${fmtDuration(n.duration_ms)}</span></div>
                <div class="node-detail-section"><h4>Output</h4>${jsonView(n.output_summary)}</div>
                ${n.error ? `<div class="node-detail-section"><h4>Error</h4>${jsonView(n.error)}</div>` : ""}
            `;
        });
    });
}

function watchExecutionLive(executionId, onUpdate) {
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    let ws;
    let pollTimer;
    let closed = false;

    async function poll() {
        if (closed) return;
        try {
            const updated = await API.get(`/api/executions/${executionId}`);
            onUpdate(updated);
            if (updated.status === "queued" || updated.status === "running") {
                pollTimer = setTimeout(poll, 1500);
            }
        } catch (e) { pollTimer = setTimeout(poll, 3000); }
    }

    try {
        ws = new WebSocket(`${proto}//${location.host}/ws/executions/${executionId}`);
        ws.onmessage = async () => {
            try { const updated = await API.get(`/api/executions/${executionId}`); onUpdate(updated); } catch (e) {}
        };
        ws.onerror = () => { if (!pollTimer) poll(); };
        ws.onclose = () => { if (!closed && !pollTimer) poll(); };
    } catch (e) {
        poll();
    }

    window.addEventListener("hashchange", function cleanup() {
        closed = true;
        if (ws) try { ws.close(); } catch (e) {}
        if (pollTimer) clearTimeout(pollTimer);
        window.removeEventListener("hashchange", cleanup);
    }, { once: true });
}

/* ---------------------------------------------------------------------------
   Webhooks
   --------------------------------------------------------------------------- */
async function renderWebhooks(content) {
    content.innerHTML = `<div class="loading-splash">Loading webhooks&hellip;</div>`;
    const [webhooks, workflows] = await Promise.all([API.get("/api/webhooks"), API.get("/api/workflows")]);
    content.innerHTML = `
        <div class="page-header">
            <div><h1>Webhooks</h1><p>Each webhook is a securely random, unguessable URL that triggers a workflow.</p></div>
            <div class="page-actions"><button class="btn btn-primary" id="new-wh-btn">+ New Webhook</button></div>
        </div>
        <div class="table-wrap"><table>
            <thead><tr><th>Workflow</th><th>Mode</th><th>URL</th><th>Secret</th><th>Last Triggered</th><th>Total</th><th></th></tr></thead>
            <tbody>${webhooks.length ? webhooks.map(w => {
                const wf = workflows.find(x => x.id === w.workflow_id);
                const fullUrl = `${location.origin}${w.url}`;
                return `
                <tr>
                    <td>${escapeHtml(wf ? wf.name : w.workflow_id)}</td>
                    <td>${statusPill(w.mode === "production" ? "active" : "draft")}</td>
                    <td><code style="font-size:11.5px;">${escapeHtml(fullUrl)}</code> <button class="link-btn copy-url" data-url="${escapeHtml(fullUrl)}">copy</button></td>
                    <td>${w.has_secret ? `set (${escapeHtml(w.secret_preview || "")})` : "none"}</td>
                    <td>${w.last_triggered_at ? timeAgo(w.last_triggered_at) : "never"}</td>
                    <td>${w.total_triggers}</td>
                    <td><button class="btn btn-sm btn-danger del-wh" data-id="${w.webhook_id}">Delete</button></td>
                </tr>`;
            }).join("") : `<tr class="empty-row"><td colspan="7">No webhooks yet. Create one for a workflow that has a Webhook Trigger node.</td></tr>`}
            </tbody>
        </table></div>
    `;
    content.querySelectorAll(".copy-url").forEach(btn => btn.addEventListener("click", () => {
        navigator.clipboard?.writeText(btn.dataset.url);
        toast("Webhook URL copied.", "success");
    }));
    content.querySelectorAll(".del-wh").forEach(btn => btn.addEventListener("click", async () => {
        await API.del(`/api/webhooks/${btn.dataset.id}`);
        renderWebhooks(content);
    }));
    document.getElementById("new-wh-btn").addEventListener("click", () => {
        modal({
            title: "New Webhook",
            bodyHtml: `
                <div class="field"><label>Workflow</label><select id="wh-workflow">${workflows.map(w => `<option value="${w.id}">${escapeHtml(w.name)}</option>`).join("")}</select></div>
                <div class="field"><label>Mode</label><select id="wh-mode"><option value="test">Test</option><option value="production">Production</option></select>
                    <div class="help">Production webhooks only execute while the workflow is Active.</div></div>
                <div class="field"><label>Secret (optional)</label><input type="text" id="wh-secret" placeholder="Leave blank for no secret" />
                    <div class="help">Sent by callers as the X-FlowForge-Secret header. Shown in full only once, right after creation.</div></div>
            `,
            footerHtml: `<button class="btn" data-close>Cancel</button><button class="btn btn-primary" id="create-wh-confirm">Create</button>`,
            onMount: (overlay) => {
                overlay.querySelector("#create-wh-confirm").addEventListener("click", async () => {
                    try {
                        const payload = {
                            workflow_id: overlay.querySelector("#wh-workflow").value,
                            mode: overlay.querySelector("#wh-mode").value,
                            secret: overlay.querySelector("#wh-secret").value || null,
                        };
                        const wh = await API.post("/api/webhooks", payload);
                        overlay.remove();
                        modal({
                            title: "Webhook Created",
                            bodyHtml: `
                                <div class="field"><label>URL</label><input type="text" readonly value="${location.origin}${wh.url}" /></div>
                                ${wh.secret ? `<div class="field"><label>Secret (shown once - copy it now)</label><input type="text" readonly value="${escapeHtml(wh.secret)}" /></div>` : ""}
                            `,
                            footerHtml: `<button class="btn btn-primary" data-close>Done</button>`,
                        });
                        renderWebhooks(content);
                    } catch (e) { toast(e.message, "error"); }
                });
            },
        });
    });
}

/* ---------------------------------------------------------------------------
   Schedules
   --------------------------------------------------------------------------- */
async function renderSchedules(content) {
    content.innerHTML = `<div class="loading-splash">Loading schedules&hellip;</div>`;
    const [schedules, workflows] = await Promise.all([API.get("/api/schedules"), API.get("/api/workflows")]);
    content.innerHTML = `
        <div class="page-header">
            <div><h1>Schedules</h1><p>Lightweight internal scheduler. Minimum interval is enforced to prevent runaway execution.</p></div>
            <div class="page-actions"><button class="btn btn-primary" id="new-sched-btn">+ New Schedule</button></div>
        </div>
        <div class="table-wrap"><table>
            <thead><tr><th>Workflow</th><th>Interval</th><th>Enabled</th><th>Last Run</th><th>Next Run</th><th>Last Status</th><th></th></tr></thead>
            <tbody>${schedules.length ? schedules.map(s => {
                const wf = workflows.find(x => x.id === s.workflow_id);
                return `<tr>
                    <td>${escapeHtml(wf ? wf.name : s.workflow_id)}</td>
                    <td>${escapeHtml(s.description || "")} (${s.interval_seconds}s)</td>
                    <td>${s.enabled ? statusPill("active") : statusPill("inactive")}</td>
                    <td>${s.last_run_at ? timeAgo(s.last_run_at) : "never"}</td>
                    <td>${s.next_run_at ? new Date(s.next_run_at + "Z").toLocaleString() : "-"}</td>
                    <td>${escapeHtml(s.last_status || "-")}</td>
                    <td><button class="btn btn-sm toggle-sched" data-id="${s.id}" data-enabled="${s.enabled}">${s.enabled ? "Disable" : "Enable"}</button>
                        <button class="btn btn-sm btn-danger del-sched" data-id="${s.id}">Delete</button></td>
                </tr>`;
            }).join("") : `<tr class="empty-row"><td colspan="7">No schedules yet. A workflow needs a Schedule Trigger node before scheduling makes sense.</td></tr>`}
            </tbody>
        </table></div>
    `;
    content.querySelectorAll(".toggle-sched").forEach(btn => btn.addEventListener("click", async () => {
        await API.put(`/api/schedules/${btn.dataset.id}`, { enabled: btn.dataset.enabled !== "true" });
        renderSchedules(content);
    }));
    content.querySelectorAll(".del-sched").forEach(btn => btn.addEventListener("click", async () => {
        await API.del(`/api/schedules/${btn.dataset.id}`);
        renderSchedules(content);
    }));
    document.getElementById("new-sched-btn").addEventListener("click", () => {
        modal({
            title: "New Schedule",
            bodyHtml: `
                <div class="field"><label>Workflow</label><select id="sc-workflow">${workflows.map(w => `<option value="${w.id}">${escapeHtml(w.name)}</option>`).join("")}</select></div>
                <div class="field"><label>Interval (seconds, minimum 60)</label><input type="number" id="sc-interval" value="3600" min="60" /></div>
                <div class="field"><label>Description</label><input type="text" id="sc-desc" placeholder="e.g. Every hour" /></div>
            `,
            footerHtml: `<button class="btn" data-close>Cancel</button><button class="btn btn-primary" id="create-sched-confirm">Create</button>`,
            onMount: (overlay) => {
                overlay.querySelector("#create-sched-confirm").addEventListener("click", async () => {
                    try {
                        await API.post("/api/schedules", {
                            workflow_id: overlay.querySelector("#sc-workflow").value,
                            interval_seconds: parseInt(overlay.querySelector("#sc-interval").value, 10),
                            description: overlay.querySelector("#sc-desc").value,
                            enabled: true,
                        });
                        overlay.remove();
                        renderSchedules(content);
                    } catch (e) { toast(e.message, "error"); }
                });
            },
        });
    });
}

/* ---------------------------------------------------------------------------
   Data Store
   --------------------------------------------------------------------------- */
async function renderDataStore(content) {
    content.innerHTML = `<div class="loading-splash">Loading data store&hellip;</div>`;
    const collections = await API.get("/api/data/collections");
    content.innerHTML = `
        <div class="page-header"><div><h1>Data Store</h1><p>Records created by Save Data nodes. Internal only -- no raw SQL access is exposed.</p></div></div>
        <div class="grid grid-cols-3" style="margin-bottom:16px;" id="coll-grid">
            ${collections.length ? collections.map(c => `
                <div class="card" style="cursor:pointer;" data-coll="${escapeHtml(c.collection)}">
                    <div class="stat-label">${escapeHtml(c.collection)}</div>
                    <div class="stat-value">${c.count}</div>
                    <div class="stat-sub">records</div>
                </div>`).join("") : `<div class="config-empty">No data saved yet. Use a Save Data node in a workflow.</div>`}
        </div>
        <div id="coll-detail"></div>
    `;
    content.querySelectorAll("[data-coll]").forEach(el => {
        el.addEventListener("click", () => loadCollectionDetail(el.dataset.coll));
    });
    async function loadCollectionDetail(name) {
        const rows = await API.get(`/api/data/collections/${encodeURIComponent(name)}`);
        const detail = document.getElementById("coll-detail");
        detail.innerHTML = `
            <div class="card">
                <h3 style="margin-top:0;">${escapeHtml(name)}</h3>
                <div class="table-wrap"><table>
                    <thead><tr><th>Created</th><th>Data</th><th></th></tr></thead>
                    <tbody>${rows.map(r => `
                        <tr>
                            <td style="white-space:nowrap;">${timeAgo(r.created_at)}</td>
                            <td>${jsonView(r.data)}</td>
                            <td><button class="btn btn-sm btn-danger del-record" data-id="${r.id}">Delete</button></td>
                        </tr>`).join("")}
                    </tbody>
                </table></div>
            </div>`;
        detail.querySelectorAll(".del-record").forEach(btn => btn.addEventListener("click", async () => {
            await API.del(`/api/data/collections/${encodeURIComponent(name)}/${btn.dataset.id}`);
            loadCollectionDetail(name);
        }));
    }
}

/* ---------------------------------------------------------------------------
   AI Assistant
   --------------------------------------------------------------------------- */
async function renderAssistant(content) {
    content.innerHTML = `
        <div class="page-header"><div><h1>AI Workflow Assistant</h1><p>Describe what you want to automate. The assistant proposes a workflow using only supported node types -- nothing is saved until you approve it.</p></div></div>
        <div class="card" style="max-width:760px;">
            <div class="field">
                <label>Describe your automation</label>
                <textarea id="assistant-input" rows="4" placeholder="When I receive customer feedback, classify it, check whether it is urgent, save it and return a response."></textarea>
            </div>
            <button class="btn btn-primary" id="assistant-generate">Generate Proposal</button>
        </div>
        <div id="assistant-result" style="margin-top:18px;max-width:760px;"></div>
    `;
    document.getElementById("assistant-generate").addEventListener("click", async () => {
        const btn = document.getElementById("assistant-generate");
        const desc = document.getElementById("assistant-input").value.trim();
        if (!desc) { toast("Describe the automation you want first.", "warning"); return; }
        btn.disabled = true; btn.textContent = "Generating…";
        const resultEl = document.getElementById("assistant-result");
        resultEl.innerHTML = `<div class="config-empty">Thinking through node types and branching…</div>`;
        try {
            const result = await API.post("/api/ai/workflow/generate", { description: desc });
            if (!result.success) {
                resultEl.innerHTML = `<div class="card" style="border-color:var(--danger);">${escapeHtml(result.error)}</div>`;
                return;
            }
            const v = result.validation;
            resultEl.innerHTML = `
                <div class="card">
                    <h3 style="margin-top:0;">${escapeHtml(result.workflow_name)}</h3>
                    <p style="color:var(--text-muted);">${escapeHtml(result.reasoning || "")}</p>
                    <p style="font-size:12px;color:var(--text-faint);">Provider: ${escapeHtml(result.provider_used || "-")}${result.fallback_used ? " (fallback used)" : ""}</p>
                    ${result.unsupported_requirements && result.unsupported_requirements.length ? `
                        <div class="node-detail-section"><h4>Not Currently Supported</h4>
                        <ul>${result.unsupported_requirements.map(u => `<li>${escapeHtml(u)}</li>`).join("")}</ul></div>` : ""}
                    <div class="node-detail-section"><h4>Proposed Nodes (${result.definition.nodes.length})</h4>
                        <div class="tag-list">${result.definition.nodes.map(n => `<span class="tag-chip">${escapeHtml(n.type)}: ${escapeHtml(n.name)}</span>`).join("")}</div>
                    </div>
                    <div class="node-detail-section"><h4>Validation</h4>
                        ${v.valid ? '<span class="pill pill-success">Valid</span>' : '<span class="pill pill-danger">Invalid</span>'}
                        ${v.errors.length ? `<ul>${v.errors.map(e => `<li style="color:var(--danger);">${escapeHtml(e)}</li>`).join("")}</ul>` : ""}
                    </div>
                    <button class="btn btn-primary" id="assistant-create" ${v.valid ? "" : "disabled"}>Create Workflow</button>
                </div>
            `;
            const createBtn = document.getElementById("assistant-create");
            if (createBtn) createBtn.addEventListener("click", async () => {
                const wf = await API.post("/api/workflows", { name: result.workflow_name, description: result.reasoning || "", definition: result.definition });
                toast("Workflow created from AI proposal.", "success");
                location.hash = `#/workflow/${wf.id}`;
            });
        } catch (e) {
            resultEl.innerHTML = `<div class="card" style="border-color:var(--danger);">${escapeHtml(e.message)}</div>`;
        } finally {
            btn.disabled = false; btn.textContent = "Generate Proposal";
        }
    });
}

/* ---------------------------------------------------------------------------
   Analytics
   --------------------------------------------------------------------------- */
async function renderAnalytics(content) {
    content.innerHTML = `<div class="loading-splash">Loading analytics&hellip;</div>`;
    const a = await API.get("/api/analytics");
    const maxUsed = Math.max(1, ...a.most_used_workflows.map(w => w.executions));
    const maxFail = Math.max(1, ...a.most_failed_nodes.map(w => w.failures));
    content.innerHTML = `
        <div class="page-header"><div><h1>Analytics</h1><p>Computed directly from real execution history -- never randomly generated.</p></div></div>
        <div class="grid grid-cols-4" style="margin-bottom:18px;">
            <div class="card stat-card"><div class="stat-label">Total Executions</div><div class="stat-value">${a.total_executions}</div></div>
            <div class="card stat-card"><div class="stat-label">Success Rate</div><div class="stat-value">${a.success_rate}%</div></div>
            <div class="card stat-card"><div class="stat-label">Avg Duration</div><div class="stat-value">${fmtDuration(a.average_duration_ms)}</div></div>
            <div class="card stat-card"><div class="stat-label">AI Fallback Count</div><div class="stat-value">${a.ai_fallback_count}</div></div>
        </div>
        <div class="grid grid-cols-2">
            <div class="card">
                <h3 style="margin-top:0;">Most Used Workflows</h3>
                ${a.most_used_workflows.length ? a.most_used_workflows.map(w => `
                    <div style="margin-bottom:10px;">
                        <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;"><span>${escapeHtml(w.workflow_name)}</span><span>${w.executions}</span></div>
                        <div class="mini-bar"><div style="width:${(w.executions / maxUsed) * 100}%"></div></div>
                    </div>`).join("") : `<div class="config-empty">No data yet.</div>`}
            </div>
            <div class="card">
                <h3 style="margin-top:0;">Most Failed Nodes</h3>
                ${a.most_failed_nodes.length ? a.most_failed_nodes.map(w => `
                    <div style="margin-bottom:10px;">
                        <div style="display:flex;justify-content:space-between;font-size:12.5px;margin-bottom:4px;"><span>${escapeHtml(w.node_type)}</span><span>${w.failures}</span></div>
                        <div class="mini-bar"><div style="width:${(w.failures / maxFail) * 100}%;background:var(--danger);"></div></div>
                    </div>`).join("") : `<div class="config-empty">No failures recorded.</div>`}
            </div>
        </div>
        <div class="card" style="margin-top:16px;">
            <h3 style="margin-top:0;">AI Provider Usage</h3>
            ${a.ai_provider_usage.length ? `<div class="table-wrap"><table><thead><tr><th>Provider</th><th>Calls</th></tr></thead><tbody>
                ${a.ai_provider_usage.map(p => `<tr><td>${escapeHtml(p.provider)}</td><td>${p.calls}</td></tr>`).join("")}
            </tbody></table></div>` : `<div class="config-empty">No AI calls yet.</div>`}
        </div>
    `;
}

/* ---------------------------------------------------------------------------
   AI Providers
   --------------------------------------------------------------------------- */
async function renderProviders(content) {
    content.innerHTML = `<div class="loading-splash">Loading providers&hellip;</div>`;
    const providers = await API.get("/api/ai/providers");
    content.innerHTML = `
        <div class="page-header"><div><h1>AI Providers</h1><p>Configured via environment variables. Keys are never sent to the browser.</p></div></div>
        <div class="grid grid-cols-3" id="provider-grid">
            ${providers.map(p => `
                <div class="card">
                    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
                        <h3 style="margin:0;">${escapeHtml(p.name)}</h3>
                        ${p.configured ? '<span class="pill pill-success">Configured</span>' : '<span class="pill pill-muted">Not Configured</span>'}
                    </div>
                    <button class="btn btn-sm test-provider" data-id="${p.id}" ${p.configured ? "" : "disabled"}>Test Connection</button>
                    <div class="test-result" id="test-${p.id}" style="margin-top:8px;font-size:12px;"></div>
                </div>
            `).join("")}
        </div>
        <div class="card" style="margin-top:16px;">
            <h3 style="margin-top:0;">Automatic Fallback Order</h3>
            <p style="color:var(--text-muted);">When an AI node is set to "Automatic", FlowForge tries providers in this order, moving on only if one actually fails (missing key, invalid key, rate limit, timeout, outage, or malformed response).</p>
        </div>
    `;
    content.querySelectorAll(".test-provider").forEach(btn => btn.addEventListener("click", async () => {
        const out = document.getElementById(`test-${btn.dataset.id}`);
        out.textContent = "Testing…";
        try {
            const r = await API.post(`/api/ai/test/${btn.dataset.id}`);
            out.innerHTML = r.healthy ? '<span class="pill pill-success">Healthy</span>' : `<span class="pill pill-danger">Failed</span> ${escapeHtml(r.message || "")}`;
        } catch (e) {
            out.innerHTML = `<span class="pill pill-danger">Error</span> ${escapeHtml(e.message)}`;
        }
    }));
}

/* ---------------------------------------------------------------------------
   Settings
   --------------------------------------------------------------------------- */
async function renderSettings(content) {
    content.innerHTML = `
        <div class="page-header"><div><h1>Settings</h1><p>Platform configuration is environment-driven for security -- see .env.example and README.md.</p></div></div>
        <div class="grid grid-cols-2">
            <div class="card">
                <h3 style="margin-top:0;">Appearance</h3>
                <div class="field"><label>Theme</label>
                    <select id="settings-theme">
                        <option value="dark">Dark</option>
                        <option value="light">Light</option>
                    </select>
                </div>
            </div>
            <div class="card">
                <h3 style="margin-top:0;">About</h3>
                <p style="color:var(--text-muted);font-size:13px;">FlowForge AI is a visual AI workflow automation and orchestration platform. Node behaviour, limits, and AI provider keys are configured via environment variables and cannot be changed from this UI, by design -- secrets never reach the browser.</p>
                <p style="color:var(--text-faint);font-size:12px;">Built by Oleh Datsyk.</p>
            </div>
        </div>
    `;
    const sel = document.getElementById("settings-theme");
    sel.value = document.documentElement.getAttribute("data-theme") || "dark";
    sel.addEventListener("change", () => {
        document.documentElement.setAttribute("data-theme", sel.value);
        localStorage.setItem("flowforge-theme", sel.value);
    });
}
