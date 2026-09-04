/* =============================================================================
   FlowForge AI - Visual Workflow Editor
   A genuinely functional SVG-based node/edge canvas: drag nodes from the
   library, connect ports, configure nodes from a schema-driven form, then
   Validate / Save / Run / Activate. No external graph library, no build step.
   ============================================================================= */

const NODE_W = 190;
const PORT_R = 6;
const HEADER_H = 40;
const ROW_H = 20;

function slug(v) { return String(v).trim().toLowerCase().replace(/[^a-z0-9_]/g, "_") || "case"; }
function genId(prefix) { return `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 7)}`; }

async function renderWorkflowEditorPage(content, workflowId) {
    const state = {
        workflowId,
        workflow: null,
        nodeTypes: {},
        categories: {},
        nodes: [],
        edges: [],
        selectedNodeId: null,
        viewBox: { x: -40, y: -40, w: 1400, h: 900 },
        dirty: false,
        saveTimer: null,
        ws: null,
        pollTimer: null,
        execution: null, // {id, node_executions: {node_id: {...}}, status}
        dragMode: null, // 'pan' | 'move' | 'connect'
        dragData: null,
        cleanupFns: [],
    };

    const [wf, nodeTypesRes] = await Promise.all([
        API.get(`/api/workflows/${workflowId}`),
        API.get("/api/node-types"),
    ]);
    state.workflow = wf;
    state.nodes = JSON.parse(JSON.stringify(wf.definition.nodes || []));
    state.edges = JSON.parse(JSON.stringify(wf.definition.edges || []));
    nodeTypesRes.node_types.forEach(t => { state.nodeTypes[t.type] = t; });
    state.categories = nodeTypesRes.categories;

    content.innerHTML = buildEditorShell(state);
    wireTopbar(state, content);
    wireLibrary(state, content);
    initCanvas(state, content);
    renderCanvas(state, content);
    renderConfigPanel(state, content);
    renderExecPanel(state, content);

    const cleanup = () => {
        state.cleanupFns.forEach(fn => { try { fn(); } catch (e) {} });
        if (state.ws) try { state.ws.close(); } catch (e) {}
        if (state.pollTimer) clearTimeout(state.pollTimer);
    };
    window.addEventListener("hashchange", cleanup, { once: true });
}

function buildEditorShell(state) {
    const catOrder = ["Triggers", "AI", "Logic", "Data", "Integrations", "Storage", "Utility", "Notifications"];
    return `
    <div class="editor-shell">
        <div class="editor-topbar">
            <input class="wf-name" id="wf-name-input" value="${escapeHtml(state.workflow.name)}" />
            ${statusPill(state.workflow.status)}
            <span class="save-state" id="save-state"></span>
            <div class="spacer"></div>
            <button class="btn btn-sm" id="btn-validate">Validate</button>
            <button class="btn btn-sm" id="btn-fit">Fit View</button>
            <button class="btn btn-sm" id="btn-save">Save</button>
            <button class="btn btn-sm btn-primary" id="btn-run">&#9654; Run Workflow</button>
            <button class="btn btn-sm" id="btn-activate">${state.workflow.status === "active" ? "Deactivate" : "Activate"}</button>
        </div>
        <div class="editor-body">
            <div class="node-library">
                <input type="text" class="node-library-search" placeholder="Search nodes…" id="lib-search" />
                <div id="lib-categories">
                    ${catOrder.filter(c => state.categories[c]).map(cat => `
                        <div class="node-lib-category" data-cat="${escapeHtml(cat)}">
                            <h4>${escapeHtml(cat)}</h4>
                            ${state.categories[cat].map(t => `
                                <div class="node-lib-item" draggable="true" data-type="${t.type}" title="${escapeHtml(t.description)}">
                                    <span class="node-lib-icon">&#9670;</span>${escapeHtml(t.display_name)}
                                </div>`).join("")}
                        </div>`).join("")}
                </div>
            </div>
            <div class="canvas-wrap" id="canvas-wrap">
                <svg id="canvas" xmlns="http://www.w3.org/2000/svg">
                    <g id="edges-layer"></g>
                    <g id="nodes-layer"></g>
                    <path id="temp-edge" class="temp-edge" d="" style="display:none;"></path>
                </svg>
                <div class="canvas-toolbar">
                    <button class="btn btn-sm" id="zoom-in">+</button>
                    <button class="btn btn-sm" id="zoom-out">-</button>
                </div>
            </div>
            <div class="config-panel" id="config-panel"></div>
        </div>
        <div class="exec-panel" id="exec-panel"></div>
    </div>`;
}

/* ---------------------------------------------------------------------------
   Topbar wiring
   --------------------------------------------------------------------------- */
function wireTopbar(state, content) {
    document.getElementById("wf-name-input").addEventListener("input", () => { markDirty(state); });
    document.getElementById("btn-save").addEventListener("click", () => saveWorkflow(state));
    document.getElementById("btn-validate").addEventListener("click", () => validateWorkflow(state));
    document.getElementById("btn-fit").addEventListener("click", () => { fitView(state); renderCanvas(state, content); });
    document.getElementById("btn-run").addEventListener("click", () => openRunModal(state, content));
    document.getElementById("btn-activate").addEventListener("click", () => toggleActivate(state, content));
    document.getElementById("zoom-in").addEventListener("click", () => zoomCanvas(state, content, 0.85));
    document.getElementById("zoom-out").addEventListener("click", () => zoomCanvas(state, content, 1.18));
}

function markDirty(state) {
    state.dirty = true;
    const el = document.getElementById("save-state");
    if (el) el.textContent = "Unsaved changes";
    if (state.saveTimer) clearTimeout(state.saveTimer);
    state.saveTimer = setTimeout(() => saveWorkflow(state, true), 1500);
}

function collectDefinition(state) {
    return { nodes: state.nodes, edges: state.edges, variables: state.workflow.definition.variables || {} };
}

async function saveWorkflow(state, silent) {
    const nameInput = document.getElementById("wf-name-input");
    const el = document.getElementById("save-state");
    if (el) el.textContent = "Saving…";
    try {
        const payload = { name: nameInput ? nameInput.value.trim() || "Untitled Workflow" : state.workflow.name, definition: collectDefinition(state) };
        const updated = await API.put(`/api/workflows/${state.workflowId}`, payload);
        state.workflow = updated;
        state.dirty = false;
        if (el) el.textContent = "Saved";
        if (!silent) toast("Workflow saved.", "success");
    } catch (e) {
        if (el) el.textContent = "Save failed";
        toast(e.message, "error");
    }
}

async function validateWorkflow(state) {
    await saveWorkflow(state, true);
    try {
        const result = await API.post(`/api/workflows/${state.workflowId}/validate`);
        renderValidationResult(state, result);
        if (result.valid) toast("Workflow is valid.", "success");
        else toast(`${result.errors.length} validation error(s) found.`, "error");
    } catch (e) { toast(e.message, "error"); }
}

async function toggleActivate(state, content) {
    try {
        if (state.workflow.status === "active") {
            state.workflow = await API.post(`/api/workflows/${state.workflowId}/deactivate`);
            toast("Workflow deactivated.", "warning");
        } else {
            await saveWorkflow(state, true);
            state.workflow = await API.post(`/api/workflows/${state.workflowId}/activate`);
            toast("Workflow activated.", "success");
        }
        document.getElementById("btn-activate").textContent = state.workflow.status === "active" ? "Deactivate" : "Activate";
        const pill = document.querySelector(".editor-topbar .pill");
        if (pill) pill.outerHTML = statusPill(state.workflow.status);
    } catch (e) { toast(e.message, "error"); }
}

function openRunModal(state, content) {
    const trigger = state.nodes.find(n => n.type === "manual_trigger");
    const defaultInput = (trigger && trigger.config && trigger.config.initial_input) || {};
    modal({
        title: "Run Workflow",
        bodyHtml: `
            <div class="field"><label>Input (JSON)</label><textarea id="run-input" rows="8">${escapeHtml(JSON.stringify(defaultInput, null, 2))}</textarea></div>
            <div class="help">This becomes the trigger data available as <code>{{trigger.body...}}</code> inside the workflow.</div>
        `,
        footerHtml: `<button class="btn" data-close>Cancel</button><button class="btn btn-primary" id="confirm-run">Run</button>`,
        onMount: (overlay) => {
            overlay.querySelector("#confirm-run").addEventListener("click", async () => {
                let input;
                try { input = JSON.parse(overlay.querySelector("#run-input").value || "{}"); }
                catch (e) { toast("Input must be valid JSON.", "error"); return; }
                overlay.remove();
                try {
                    const result = await API.post(`/api/workflows/${state.workflowId}/run`, { input });
                    if (result.status === "failed") {
                        toast("Workflow failed validation: " + (result.errors || []).join("; "), "error");
                        return;
                    }
                    toast("Workflow execution started.", "success");
                    attachExecution(state, content, result.execution_id);
                } catch (e) { toast(e.message, "error"); }
            });
        },
    });
}

/* ---------------------------------------------------------------------------
   Node library (drag + click to add)
   --------------------------------------------------------------------------- */
function wireLibrary(state, content) {
    content.querySelectorAll(".node-lib-item").forEach(item => {
        item.addEventListener("dragstart", (e) => {
            e.dataTransfer.setData("text/plain", item.dataset.type);
        });
        item.addEventListener("click", () => {
            addNode(state, content, item.dataset.type, { x: 60 + Math.random() * 200, y: 60 + Math.random() * 200 });
        });
    });
    document.getElementById("lib-search").addEventListener("input", (e) => {
        const q = e.target.value.toLowerCase();
        content.querySelectorAll(".node-lib-item").forEach(item => {
            item.style.display = item.textContent.toLowerCase().includes(q) ? "" : "none";
        });
    });
}

function addNode(state, content, type, pos) {
    const typeDef = state.nodeTypes[type];
    if (!typeDef) return;
    const id = genId("node");
    const node = { id, type, name: typeDef.display_name, position: pos, config: defaultConfigFor(typeDef), on_failure: "stop", retry_count: 0, retry_delay_seconds: 2 };
    state.nodes.push(node);
    markDirty(state);
    renderCanvas(state, content);
    selectNode(state, content, id);
}

function defaultConfigFor(typeDef) {
    const cfg = {};
    (typeDef.config_schema || []).forEach(f => { if (f.default !== undefined) cfg[f.key] = JSON.parse(JSON.stringify(f.default)); });
    return cfg;
}

/* ---------------------------------------------------------------------------
   Canvas: rendering
   --------------------------------------------------------------------------- */
function getPorts(state, node) {
    const typeDef = state.nodeTypes[node.type];
    if (!typeDef) return { inputs: [], outputs: [] };
    const inputs = (typeDef.input_ports || []).map(p => ({ id: p.id, label: p.label }));
    let outputs;
    if (node.type === "switch") {
        const cases = (node.config && node.config.cases) || [];
        outputs = cases.map(c => ({ id: `case_${slug(c)}`, label: String(c) }));
        outputs.push({ id: "default", label: "Default" });
    } else {
        outputs = (typeDef.output_ports || []).map(p => ({ id: p.id, label: p.label }));
    }
    return { inputs, outputs };
}

function nodeHeight(ports) {
    const rows = Math.max(ports.inputs.length, ports.outputs.length, 1);
    return Math.max(HEADER_H + 26, HEADER_H + rows * ROW_H + 10);
}

function setViewBox(state) {
    const svg = document.getElementById("canvas");
    if (svg) svg.setAttribute("viewBox", `${state.viewBox.x} ${state.viewBox.y} ${state.viewBox.w} ${state.viewBox.h}`);
}

function renderCanvas(state, content) {
    setViewBox(state);
    const nodesLayer = document.getElementById("nodes-layer");
    const edgesLayer = document.getElementById("edges-layer");
    if (!nodesLayer || !edgesLayer) return;

    edgesLayer.innerHTML = state.edges.map(e => edgeSvg(state, e)).join("");
    nodesLayer.innerHTML = state.nodes.map(n => nodeSvg(state, n)).join("");

    wireNodeInteractions(state, content);
    wireEdgeInteractions(state, content);
}

function portPosition(state, node, portId, side) {
    const ports = getPorts(state, node);
    const list = side === "in" ? ports.inputs : ports.outputs;
    const idx = Math.max(0, list.findIndex(p => p.id === portId));
    const h = nodeHeight(ports);
    const y = HEADER_H + 14 + idx * ROW_H;
    const x = side === "in" ? node.position.x : node.position.x + NODE_W;
    return { x, y: node.position.y + Math.min(y, h - 8) };
}

function nodeSvg(state, node) {
    const typeDef = state.nodeTypes[node.type] || { display_name: node.type, category: "" };
    const ports = getPorts(state, node);
    const h = nodeHeight(ports);
    const selected = state.selectedNodeId === node.id;
    const execStatus = state.execution && state.execution.nodeStatus ? state.execution.nodeStatus[node.id] : null;
    const statusClass = execStatus ? `status-${execStatus}` : "";
    const { x, y } = node.position;

    const inputsSvg = ports.inputs.map((p, i) => {
        const py = HEADER_H + 14 + i * ROW_H;
        return `<circle class="port" data-node="${node.id}" data-port="${p.id}" data-side="in" cx="0" cy="${py}" r="${PORT_R}"></circle>
                <text class="port-label" x="10" y="${py + 3}">${escapeHtml(p.label || p.id)}</text>`;
    }).join("");
    const outputsSvg = ports.outputs.map((p, i) => {
        const py = HEADER_H + 14 + i * ROW_H;
        return `<circle class="port" data-node="${node.id}" data-port="${p.id}" data-side="out" cx="${NODE_W}" cy="${py}" r="${PORT_R}"></circle>
                <text class="port-label" x="${NODE_W - 10}" y="${py + 3}" text-anchor="end">${escapeHtml(p.label || p.id)}</text>`;
    }).join("");

    const statusLabel = execStatus ? `<text class="node-status-label node-status-${execStatus}" x="${NODE_W - 8}" y="14" text-anchor="end">${execStatus}</text>` : "";

    return `
    <g class="node-group ${selected ? "selected" : ""} ${statusClass}" data-node-id="${node.id}" transform="translate(${x},${y})">
        <rect class="node-box" width="${NODE_W}" height="${h}" rx="10"></rect>
        <rect class="node-icon-bg" x="10" y="10" width="20" height="20" rx="5"></rect>
        <text class="node-title" x="38" y="20">${escapeHtml(node.name || typeDef.display_name)}</text>
        <text class="node-type" x="38" y="32">${escapeHtml(typeDef.display_name)}</text>
        ${statusLabel}
        <circle class="node-delete-btn" cx="${NODE_W - 12}" cy="12" r="9" data-action="delete-node" data-node="${node.id}"></circle>
        <text class="node-delete-x" x="${NODE_W - 12}" y="16" text-anchor="middle" data-action="delete-node" data-node="${node.id}">&times;</text>
        ${inputsSvg}
        ${outputsSvg}
    </g>`;
}

function edgeSvg(state, edge) {
    const source = state.nodes.find(n => n.id === edge.source_node);
    const target = state.nodes.find(n => n.id === edge.target_node);
    if (!source || !target) return "";
    const p1 = portPosition(state, source, edge.source_port, "out");
    const p2 = portPosition(state, target, edge.target_port, "in");
    const dx = Math.max(40, Math.abs(p2.x - p1.x) / 2);
    const path = `M ${p1.x} ${p1.y} C ${p1.x + dx} ${p1.y}, ${p2.x - dx} ${p2.y}, ${p2.x} ${p2.y}`;
    const active = state.execution && state.execution.activeEdges && state.execution.activeEdges.has(edge.id);
    return `<g>
        <path class="edge-path ${active ? "active-flow" : ""}" d="${path}"></path>
        <path class="edge-hit" data-edge="${edge.id}" d="${path}"></path>
    </g>`;
}

/* ---------------------------------------------------------------------------
   Canvas interaction: pan/zoom/drag/connect
   --------------------------------------------------------------------------- */
function screenToSvg(svg, viewBox, clientX, clientY) {
    const rect = svg.getBoundingClientRect();
    const relX = (clientX - rect.left) / rect.width;
    const relY = (clientY - rect.top) / rect.height;
    return { x: viewBox.x + relX * viewBox.w, y: viewBox.y + relY * viewBox.h };
}

function initCanvas(state, content) {
    const svg = document.getElementById("canvas");
    const wrap = document.getElementById("canvas-wrap");
    fitView(state);

    let panStart = null;
    svg.addEventListener("pointerdown", (e) => {
        if (e.target === svg || e.target.id === "edges-layer" || e.target.tagName === "svg") {
            state.dragMode = "pan";
            panStart = { clientX: e.clientX, clientY: e.clientY, vb: { ...state.viewBox } };
            svg.classList.add("panning");
            svg.setPointerCapture(e.pointerId);
        }
    });
    svg.addEventListener("pointermove", (e) => {
        if (state.dragMode === "pan" && panStart) {
            const rect = svg.getBoundingClientRect();
            const dx = (e.clientX - panStart.clientX) / rect.width * panStart.vb.w;
            const dy = (e.clientY - panStart.clientY) / rect.height * panStart.vb.h;
            state.viewBox.x = panStart.vb.x - dx;
            state.viewBox.y = panStart.vb.y - dy;
            setViewBox(state);
        } else if (state.dragMode === "move-node" && state.dragData) {
            const p = screenToSvg(svg, state.viewBox, e.clientX, e.clientY);
            const node = state.nodes.find(n => n.id === state.dragData.nodeId);
            if (node) {
                node.position.x = p.x - state.dragData.offsetX;
                node.position.y = p.y - state.dragData.offsetY;
                renderCanvas(state, content);
            }
        } else if (state.dragMode === "connect" && state.dragData) {
            const p = screenToSvg(svg, state.viewBox, e.clientX, e.clientY);
            const tempEdge = document.getElementById("temp-edge");
            const src = state.dragData.from;
            const dx = Math.max(40, Math.abs(p.x - src.x) / 2);
            tempEdge.setAttribute("d", `M ${src.x} ${src.y} C ${src.x + dx} ${src.y}, ${p.x - dx} ${p.y}, ${p.x} ${p.y}`);
            tempEdge.style.display = "";
        }
    });
    svg.addEventListener("pointerup", (e) => {
        if (state.dragMode === "connect" && state.dragData) {
            finishConnect(state, content, e);
        }
        if (state.dragMode === "move-node" && state.dragData) {
            const moved = Math.hypot(e.clientX - state.dragData.startClientX, e.clientY - state.dragData.startClientY);
            if (moved < 4) {
                selectNode(state, content, state.dragData.nodeId);
            } else {
                markDirty(state);
            }
        }
        state.dragMode = null;
        state.dragData = null;
        panStart = null;
        svg.classList.remove("panning");
        document.getElementById("temp-edge").style.display = "none";
    });
    svg.addEventListener("wheel", (e) => {
        e.preventDefault();
        zoomCanvas(state, content, e.deltaY > 0 ? 1.08 : 0.93, e.clientX, e.clientY);
    }, { passive: false });

    wrap.addEventListener("dragover", (e) => e.preventDefault());
    wrap.addEventListener("drop", (e) => {
        e.preventDefault();
        const type = e.dataTransfer.getData("text/plain");
        if (!type) return;
        const p = screenToSvg(svg, state.viewBox, e.clientX, e.clientY);
        addNode(state, content, type, { x: p.x - NODE_W / 2, y: p.y - 20 });
    });
}

function zoomCanvas(state, content, factor, clientX, clientY) {
    const svg = document.getElementById("canvas");
    const rect = svg.getBoundingClientRect();
    const cx = clientX !== undefined ? (clientX - rect.left) / rect.width : 0.5;
    const cy = clientY !== undefined ? (clientY - rect.top) / rect.height : 0.5;
    const newW = Math.min(4000, Math.max(400, state.viewBox.w * factor));
    const newH = Math.min(3000, Math.max(300, state.viewBox.h * factor));
    state.viewBox.x += (state.viewBox.w - newW) * cx;
    state.viewBox.y += (state.viewBox.h - newH) * cy;
    state.viewBox.w = newW;
    state.viewBox.h = newH;
    setViewBox(state);
}

function fitView(state) {
    if (!state.nodes.length) { state.viewBox = { x: -40, y: -40, w: 1400, h: 900 }; return; }
    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    state.nodes.forEach(n => {
        const ports = getPorts(state, n);
        const h = nodeHeight(ports);
        minX = Math.min(minX, n.position.x); minY = Math.min(minY, n.position.y);
        maxX = Math.max(maxX, n.position.x + NODE_W); maxY = Math.max(maxY, n.position.y + h);
    });
    const pad = 80;
    state.viewBox = { x: minX - pad, y: minY - pad, w: (maxX - minX) + pad * 2, h: (maxY - minY) + pad * 2 };
}

function wireNodeInteractions(state, content) {
    document.querySelectorAll(".node-group").forEach(g => {
        const nodeId = g.dataset.nodeId;
        let moved = false;
        g.addEventListener("pointerdown", (e) => {
            if (e.target.dataset.action === "delete-node") return;
            if (e.target.classList.contains("port")) {
                e.stopPropagation();
                const side = e.target.dataset.side;
                if (side === "out") {
                    const node = state.nodes.find(n => n.id === nodeId);
                    const from = portPosition(state, node, e.target.dataset.port, "out");
                    state.dragMode = "connect";
                    state.dragData = { fromNode: nodeId, fromPort: e.target.dataset.port, from };
                    document.getElementById("canvas").setPointerCapture(e.pointerId);
                }
                return;
            }
            const svg = document.getElementById("canvas");
            const p = screenToSvg(svg, state.viewBox, e.clientX, e.clientY);
            const node = state.nodes.find(n => n.id === nodeId);
            state.dragMode = "move-node";
            state.dragData = {
                nodeId,
                offsetX: p.x - node.position.x,
                offsetY: p.y - node.position.y,
                startClientX: e.clientX,
                startClientY: e.clientY,
            };
            svg.setPointerCapture(e.pointerId);
            e.stopPropagation();
        });
        g.addEventListener("click", (e) => {
            if (e.target.dataset.action === "delete-node") {
                deleteNode(state, content, nodeId);
            }
            // Plain selection is handled on pointerup (see initCanvas) so
            // that a real drag never also fires a click-selection.
        });
    });
}

function wireEdgeInteractions(state, content) {
    document.querySelectorAll(".edge-hit").forEach(hit => {
        hit.addEventListener("click", (e) => {
            e.stopPropagation();
            state.edges = state.edges.filter(ed => ed.id !== hit.dataset.edge);
            markDirty(state);
            renderCanvas(state, content);
        });
    });
    document.querySelectorAll(".port[data-side='in']").forEach(portEl => {
        portEl.addEventListener("pointerup", (e) => {
            if (state.dragMode === "connect") {
                e.stopPropagation();
                completeConnectAt(state, content, portEl.dataset.node, portEl.dataset.port);
            }
        });
    });
}

function finishConnect(state, content, evt) {
    const el = document.elementFromPoint(evt.clientX, evt.clientY);
    if (el && el.classList.contains("port") && el.dataset.side === "in") {
        completeConnectAt(state, content, el.dataset.node, el.dataset.port);
    }
}

function completeConnectAt(state, content, targetNode, targetPort) {
    const { fromNode, fromPort } = state.dragData || {};
    if (!fromNode || fromNode === targetNode) return;
    const exists = state.edges.some(e => e.source_node === fromNode && e.source_port === fromPort && e.target_node === targetNode && e.target_port === targetPort);
    if (exists) { toast("That connection already exists.", "warning"); return; }
    const targetTypeDef = state.nodeTypes[state.nodes.find(n => n.id === targetNode).type];
    if (targetTypeDef && targetTypeDef.is_trigger) { toast("Trigger nodes cannot have an incoming connection.", "error"); return; }
    state.edges.push({ id: genId("edge"), source_node: fromNode, source_port: fromPort, target_node: targetNode, target_port: targetPort });
    markDirty(state);
    renderCanvas(state, content);
}

function deleteNode(state, content, nodeId) {
    state.nodes = state.nodes.filter(n => n.id !== nodeId);
    state.edges = state.edges.filter(e => e.source_node !== nodeId && e.target_node !== nodeId);
    if (state.selectedNodeId === nodeId) state.selectedNodeId = null;
    markDirty(state);
    renderCanvas(state, content);
    renderConfigPanel(state, content);
}

function selectNode(state, content, nodeId) {
    state.selectedNodeId = nodeId;
    renderCanvas(state, content);
    renderConfigPanel(state, content);
}

/* ---------------------------------------------------------------------------
   Config panel (schema-driven forms)
   --------------------------------------------------------------------------- */
function renderConfigPanel(state, content) {
    const panel = document.getElementById("config-panel");
    if (!panel) return;
    const node = state.nodes.find(n => n.id === state.selectedNodeId);
    if (!node) {
        panel.innerHTML = `<div class="config-empty">Select a node to configure it, or drag one in from the library.</div>`;
        return;
    }
    const typeDef = state.nodeTypes[node.type] || { config_schema: [], description: "" };
    panel.innerHTML = `
        <h3>${escapeHtml(typeDef.display_name)}</h3>
        <div class="subtitle">${escapeHtml(typeDef.description)}</div>
        <div class="field"><label>Node Name</label><input type="text" id="cfg-node-name" value="${escapeHtml(node.name)}" /></div>
        <div id="cfg-fields"></div>
        <div class="field"><label>On Failure</label>
            <select id="cfg-on-failure">
                <option value="stop" ${node.on_failure === "stop" ? "selected" : ""}>Stop Workflow</option>
                <option value="continue" ${node.on_failure === "continue" ? "selected" : ""}>Continue</option>
                <option value="retry" ${node.on_failure === "retry" ? "selected" : ""}>Retry</option>
            </select>
        </div>
        <div id="cfg-retry-fields"></div>
    `;
    document.getElementById("cfg-node-name").addEventListener("input", (e) => { node.name = e.target.value; markDirty(state); });
    document.getElementById("cfg-on-failure").addEventListener("change", (e) => { node.on_failure = e.target.value; markDirty(state); renderConfigPanel(state, content); });

    if (node.on_failure === "retry") {
        document.getElementById("cfg-retry-fields").innerHTML = `
            <div class="field"><label>Retry Count (max 3)</label><input type="number" id="cfg-retry-count" min="0" max="3" value="${node.retry_count || 0}" /></div>
            <div class="field"><label>Retry Delay (seconds)</label><input type="number" id="cfg-retry-delay" min="1" max="30" value="${node.retry_delay_seconds || 2}" /></div>
            <div class="help">Retrying nodes with external side effects (HTTP POST/PUT/DELETE, notifications) may repeat that side effect.</div>
        `;
        document.getElementById("cfg-retry-count").addEventListener("input", (e) => { node.retry_count = parseInt(e.target.value || "0", 10); markDirty(state); });
        document.getElementById("cfg-retry-delay").addEventListener("input", (e) => { node.retry_delay_seconds = parseInt(e.target.value || "2", 10); markDirty(state); });
    } else {
        document.getElementById("cfg-retry-fields").innerHTML = "";
    }

    const fieldsHost = document.getElementById("cfg-fields");
    (typeDef.config_schema || []).forEach(field => {
        fieldsHost.appendChild(renderConfigField(state, content, node, field));
    });

    if (state.execution && state.execution.nodeExecMap && state.execution.nodeExecMap[node.id]) {
        const run = state.execution.nodeExecMap[node.id];
        const box = document.createElement("div");
        box.className = "node-detail-section";
        box.innerHTML = `<h4>Last Run</h4>${statusPill(run.status)} ${fmtDuration(run.duration_ms)}
            <div style="margin-top:8px;">${jsonView(run.output_summary)}</div>
            ${run.error ? jsonView(run.error) : ""}`;
        fieldsHost.appendChild(box);
    }
}

function renderConfigField(state, content, node, field) {
    const wrapper = document.createElement("div");
    wrapper.className = "field";
    const value = node.config[field.key];
    const label = document.createElement("label");
    label.textContent = field.label;
    wrapper.appendChild(label);

    const commit = (v) => { node.config[field.key] = v; markDirty(state); };

    switch (field.type) {
        case "textarea": {
            const ta = document.createElement("textarea");
            ta.value = value ?? "";
            ta.addEventListener("input", () => commit(ta.value));
            wrapper.appendChild(ta);
            break;
        }
        case "number": {
            const inp = document.createElement("input");
            inp.type = "number"; inp.value = value ?? field.default ?? 0;
            inp.addEventListener("input", () => commit(parseFloat(inp.value)));
            wrapper.appendChild(inp);
            break;
        }
        case "select": {
            const sel = document.createElement("select");
            (field.options || []).forEach(o => {
                const opt = document.createElement("option");
                opt.value = o; opt.textContent = o; opt.selected = (value ?? field.default) === o;
                sel.appendChild(opt);
            });
            sel.addEventListener("change", () => { commit(sel.value); renderCanvas(state, content); });
            wrapper.appendChild(sel);
            break;
        }
        case "json": {
            const ta = document.createElement("textarea");
            ta.value = value !== undefined ? JSON.stringify(value, null, 2) : "";
            ta.rows = 5;
            ta.addEventListener("blur", () => {
                if (!ta.value.trim()) { commit(undefined); return; }
                try { commit(JSON.parse(ta.value)); ta.style.borderColor = ""; }
                catch (e) { ta.style.borderColor = "var(--danger)"; toast(`Invalid JSON in "${field.label}" - not saved.`, "error"); }
            });
            wrapper.appendChild(ta);
            break;
        }
        case "key_value": {
            wrapper.appendChild(renderKeyValueEditor(value || {}, commit));
            break;
        }
        case "field_list": {
            wrapper.appendChild(renderFieldListEditor(value || [], commit));
            break;
        }
        case "string_list": {
            wrapper.appendChild(renderStringListEditor(value || [], commit));
            break;
        }
        case "schema_editor": {
            wrapper.appendChild(renderSchemaEditor(value || {}, commit));
            break;
        }
        case "transform_ops": {
            wrapper.appendChild(renderTransformOpsEditor(value || [], commit));
            break;
        }
        case "read_filters": {
            wrapper.appendChild(renderReadFiltersEditor(value || [], commit));
            break;
        }
        case "webhook_info": {
            const div = document.createElement("div");
            div.className = "help";
            div.innerHTML = `Save this workflow, then go to <a href="#/webhooks" style="color:var(--accent);">Webhooks</a> to create and manage the URL for this trigger.`;
            wrapper.appendChild(div);
            break;
        }
        case "schedule_info": {
            const div = document.createElement("div");
            div.className = "help";
            div.innerHTML = `Save this workflow, then go to <a href="#/schedules" style="color:var(--accent);">Schedules</a> to set a recurring interval.`;
            wrapper.appendChild(div);
            break;
        }
        default: {
            const inp = document.createElement("input");
            inp.type = "text"; inp.value = value ?? "";
            inp.addEventListener("input", () => commit(inp.value));
            wrapper.appendChild(inp);
        }
    }
    if (field.help) {
        const help = document.createElement("div");
        help.className = "help";
        help.textContent = field.help;
        wrapper.appendChild(help);
    }
    return wrapper;
}

function renderKeyValueEditor(obj, commit) {
    const container = document.createElement("div");
    let rows = Object.entries(obj || {});
    function redraw() {
        container.innerHTML = "";
        rows.forEach((row, i) => {
            const r = document.createElement("div");
            r.className = "kv-row";
            r.innerHTML = `<input type="text" placeholder="Key" value="${escapeHtml(row[0])}"><input type="text" placeholder="Value" value="${escapeHtml(row[1])}"><button class="btn btn-sm" type="button">&times;</button>`;
            const [kInput, vInput, delBtn] = r.children;
            kInput.addEventListener("input", () => { rows[i][0] = kInput.value; sync(); });
            vInput.addEventListener("input", () => { rows[i][1] = vInput.value; sync(); });
            delBtn.addEventListener("click", () => { rows.splice(i, 1); redraw(); sync(); });
            container.appendChild(r);
        });
        const addBtn = document.createElement("button");
        addBtn.className = "btn btn-sm"; addBtn.type = "button"; addBtn.textContent = "+ Add";
        addBtn.addEventListener("click", () => { rows.push(["", ""]); redraw(); });
        container.appendChild(addBtn);
    }
    function sync() { commit(Object.fromEntries(rows.filter(r => r[0]))); }
    redraw();
    return container;
}

function renderFieldListEditor(fields, commit) {
    const container = document.createElement("div");
    let rows = fields.map(f => ({ ...f }));
    function redraw() {
        container.innerHTML = "";
        rows.forEach((f, i) => {
            const r = document.createElement("div");
            r.className = "op-row";
            r.innerHTML = `
                <div>
                    <input type="text" placeholder="field name" value="${escapeHtml(f.name || "")}" style="margin-bottom:4px;">
                    <select style="margin-bottom:4px;">
                        ${["text", "number", "boolean", "json"].map(t => `<option value="${t}" ${f.type === t ? "selected" : ""}>${t}</option>`).join("")}
                    </select>
                    <input type="text" placeholder="value (or {{expression}})" value="${escapeHtml(f.value ?? "")}">
                </div>
                <button class="btn btn-sm" type="button">&times;</button>`;
            const [nameEl, typeEl, valEl] = r.querySelector("div").children;
            const delBtn = r.querySelector("button");
            nameEl.addEventListener("input", () => { f.name = nameEl.value; sync(); });
            typeEl.addEventListener("change", () => { f.type = typeEl.value; sync(); });
            valEl.addEventListener("input", () => { f.value = valEl.value; sync(); });
            delBtn.addEventListener("click", () => { rows.splice(i, 1); redraw(); sync(); });
            container.appendChild(r);
        });
        const addBtn = document.createElement("button");
        addBtn.className = "btn btn-sm"; addBtn.type = "button"; addBtn.textContent = "+ Add Field";
        addBtn.addEventListener("click", () => { rows.push({ name: "", type: "text", value: "" }); redraw(); });
        container.appendChild(addBtn);
    }
    function sync() { commit(rows.map(r => ({ ...r }))); }
    redraw();
    return container;
}

function renderStringListEditor(list, commit) {
    const container = document.createElement("div");
    let items = [...list];
    function redraw() {
        container.innerHTML = `<div class="tag-list" style="margin-bottom:8px;"></div><input type="text" placeholder="Type and press Enter">`;
        const tagList = container.querySelector(".tag-list");
        items.forEach((item, i) => {
            const chip = document.createElement("span");
            chip.className = "tag-chip";
            chip.innerHTML = `${escapeHtml(item)} <button type="button">&times;</button>`;
            chip.querySelector("button").addEventListener("click", () => { items.splice(i, 1); redraw(); commit([...items]); });
            tagList.appendChild(chip);
        });
        const input = container.querySelector("input");
        input.addEventListener("keydown", (e) => {
            if (e.key === "Enter" && input.value.trim()) {
                items.push(input.value.trim());
                commit([...items]);
                redraw();
            }
        });
    }
    redraw();
    return container;
}

function renderSchemaEditor(schemaObj, commit) {
    const container = document.createElement("div");
    let rows = Object.entries(schemaObj || {});
    function redraw() {
        container.innerHTML = "";
        rows.forEach((row, i) => {
            const r = document.createElement("div");
            r.className = "kv-row";
            r.innerHTML = `<input type="text" placeholder="field name" value="${escapeHtml(row[0])}">
                <select>${["string", "number", "boolean"].map(t => `<option value="${t}" ${row[1] === t ? "selected" : ""}>${t}</option>`).join("")}</select>
                <button class="btn btn-sm" type="button">&times;</button>`;
            const [nameEl, typeEl, delBtn] = r.children;
            nameEl.addEventListener("input", () => { rows[i][0] = nameEl.value; sync(); });
            typeEl.addEventListener("change", () => { rows[i][1] = typeEl.value; sync(); });
            delBtn.addEventListener("click", () => { rows.splice(i, 1); redraw(); sync(); });
            container.appendChild(r);
        });
        const addBtn = document.createElement("button");
        addBtn.className = "btn btn-sm"; addBtn.type = "button"; addBtn.textContent = "+ Add Field";
        addBtn.addEventListener("click", () => { rows.push(["", "string"]); redraw(); });
        container.appendChild(addBtn);
    }
    function sync() { commit(Object.fromEntries(rows.filter(r => r[0]))); }
    redraw();
    return container;
}

const TRANSFORM_OP_LABELS = {
    rename_field: "Rename Field", select_fields: "Select Fields", remove_fields: "Remove Fields",
    add_constant_field: "Add Constant Field", string_to_number: "String to Number", number_to_string: "Number to String",
    join_text: "Join Text", extract_json_path: "Extract JSON Path",
};
function renderTransformOpsEditor(ops, commit) {
    const container = document.createElement("div");
    let rows = ops.map(o => ({ ...o }));
    function redraw() {
        container.innerHTML = "";
        rows.forEach((op, i) => {
            const r = document.createElement("div");
            r.className = "op-row";
            const extra = transformOpExtraFieldsHtml(op);
            r.innerHTML = `<div>
                <select style="margin-bottom:4px;">${Object.entries(TRANSFORM_OP_LABELS).map(([k, l]) => `<option value="${k}" ${op.op === k ? "selected" : ""}>${l}</option>`).join("")}</select>
                <div class="op-extra">${extra}</div>
            </div><button class="btn btn-sm" type="button">&times;</button>`;
            const sel = r.querySelector("select");
            const extraDiv = r.querySelector(".op-extra");
            const delBtn = r.querySelector("button");
            sel.addEventListener("change", () => { op.op = sel.value; redraw(); sync(); });
            wireTransformOpExtraInputs(extraDiv, op, sync);
            delBtn.addEventListener("click", () => { rows.splice(i, 1); redraw(); sync(); });
            container.appendChild(r);
        });
        const addBtn = document.createElement("button");
        addBtn.className = "btn btn-sm"; addBtn.type = "button"; addBtn.textContent = "+ Add Operation";
        addBtn.addEventListener("click", () => { rows.push({ op: "rename_field" }); redraw(); });
        container.appendChild(addBtn);
    }
    function sync() { commit(rows.map(r => ({ ...r }))); }
    redraw();
    return container;
}
function transformOpExtraFieldsHtml(op) {
    switch (op.op) {
        case "rename_field": return `<input data-k="from" type="text" placeholder="from field" value="${escapeHtml(op.from || "")}"><input data-k="to" type="text" placeholder="to field" value="${escapeHtml(op.to || "")}">`;
        case "select_fields": case "remove_fields": return `<input data-k="fields" type="text" placeholder="comma,separated,fields" value="${escapeHtml((op.fields || []).join(","))}">`;
        case "add_constant_field": return `<input data-k="field" type="text" placeholder="field name" value="${escapeHtml(op.field || "")}"><input data-k="value" type="text" placeholder="value" value="${escapeHtml(op.value || "")}">`;
        case "string_to_number": case "number_to_string": return `<input data-k="field" type="text" placeholder="field name" value="${escapeHtml(op.field || "")}">`;
        case "join_text": return `<input data-k="fields" type="text" placeholder="comma,separated,fields" value="${escapeHtml((op.fields || []).join(","))}"><input data-k="separator" type="text" placeholder="separator" value="${escapeHtml(op.separator || " ")}"><input data-k="target" type="text" placeholder="target field" value="${escapeHtml(op.target || "joined")}">`;
        case "extract_json_path": return `<input data-k="path" type="text" placeholder="a.b.c" value="${escapeHtml(op.path || "")}"><input data-k="target" type="text" placeholder="target field" value="${escapeHtml(op.target || "extracted")}">`;
        default: return "";
    }
}
function wireTransformOpExtraInputs(container, op, sync) {
    container.querySelectorAll("input").forEach(inp => {
        inp.addEventListener("input", () => {
            const key = inp.dataset.k;
            if (key === "fields") op[key] = inp.value.split(",").map(s => s.trim()).filter(Boolean);
            else op[key] = inp.value;
            sync();
        });
    });
}

function renderReadFiltersEditor(filters, commit) {
    const container = document.createElement("div");
    let rows = filters.map(f => ({ ...f }));
    function redraw() {
        container.innerHTML = "";
        rows.forEach((f, i) => {
            const r = document.createElement("div");
            r.className = "op-row";
            r.innerHTML = `<div>
                <input type="text" placeholder="field" value="${escapeHtml(f.field || "")}" style="margin-bottom:4px;">
                <select style="margin-bottom:4px;">${["equals", "not_equals", "contains", "greater_than", "less_than"].map(o => `<option value="${o}" ${f.operator === o ? "selected" : ""}>${o}</option>`).join("")}</select>
                <input type="text" placeholder="value" value="${escapeHtml(f.value ?? "")}">
            </div><button class="btn btn-sm" type="button">&times;</button>`;
            const [fieldEl, opEl, valEl] = r.querySelector("div").children;
            const delBtn = r.querySelector("button");
            fieldEl.addEventListener("input", () => { f.field = fieldEl.value; sync(); });
            opEl.addEventListener("change", () => { f.operator = opEl.value; sync(); });
            valEl.addEventListener("input", () => { f.value = valEl.value; sync(); });
            delBtn.addEventListener("click", () => { rows.splice(i, 1); redraw(); sync(); });
            container.appendChild(r);
        });
        const addBtn = document.createElement("button");
        addBtn.className = "btn btn-sm"; addBtn.type = "button"; addBtn.textContent = "+ Add Filter";
        addBtn.addEventListener("click", () => { rows.push({ field: "", operator: "equals", value: "" }); redraw(); });
        container.appendChild(addBtn);
    }
    function sync() { commit(rows.map(r => ({ ...r }))); }
    redraw();
    return container;
}

/* ---------------------------------------------------------------------------
   Validation display
   --------------------------------------------------------------------------- */
function renderValidationResult(state, result) {
    const panel = document.getElementById("exec-panel");
    panel.innerHTML = `
        <div class="exec-panel-tabs"><div class="exec-tab active">Validation</div></div>
        <div class="exec-panel-body">
            ${result.valid ? '<span class="pill pill-success">Valid Workflow</span>' : '<span class="pill pill-danger">Invalid Workflow</span>'}
            ${result.errors.length ? `<div class="node-detail-section"><h4>Errors</h4>${result.errors.map(e => `<div style="color:var(--danger);margin-bottom:4px;">&bull; ${escapeHtml(e)}</div>`).join("")}</div>` : ""}
            ${result.warnings.length ? `<div class="node-detail-section"><h4>Warnings</h4>${result.warnings.map(w => `<div style="color:var(--warning);margin-bottom:4px;">&bull; ${escapeHtml(w)}</div>`).join("")}</div>` : ""}
        </div>`;
}

/* ---------------------------------------------------------------------------
   Execution panel + live monitoring
   --------------------------------------------------------------------------- */
function renderExecPanel(state, content) {
    const panel = document.getElementById("exec-panel");
    panel.innerHTML = `<div class="exec-panel-body"><div class="config-empty">Run this workflow to see live execution results here.</div></div>`;
}

function attachExecution(state, content, executionId) {
    state.execution = { id: executionId, nodeStatus: {}, activeEdges: new Set(), nodeExecMap: {} };
    renderCanvas(state, content);
    renderExecLive(state, content);

    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    let closed = false;

    async function refresh() {
        try {
            const data = await API.get(`/api/executions/${executionId}`);
            applyExecutionData(state, content, data);
            if (data.status === "queued" || data.status === "running") {
                state.pollTimer = setTimeout(refresh, 1500);
            }
        } catch (e) { state.pollTimer = setTimeout(refresh, 3000); }
    }

    try {
        state.ws = new WebSocket(`${proto}//${location.host}/ws/executions/${executionId}`);
        state.ws.onmessage = async () => {
            try { const data = await API.get(`/api/executions/${executionId}`); applyExecutionData(state, content, data); } catch (e) {}
        };
        state.ws.onerror = () => { if (!state.pollTimer) refresh(); };
        state.ws.onclose = () => { if (!closed && !state.pollTimer) refresh(); };
    } catch (e) {
        refresh();
    }
    state.cleanupFns.push(() => { closed = true; });
}

function applyExecutionData(state, content, data) {
    if (!state.execution || state.execution.id !== data.id) return;
    const nodeStatus = {};
    const nodeExecMap = {};
    (data.node_executions || []).forEach(n => { nodeStatus[n.node_id] = n.status; nodeExecMap[n.node_id] = n; });
    state.execution.nodeStatus = nodeStatus;
    state.execution.nodeExecMap = nodeExecMap;
    state.execution.status = data.status;
    state.execution.data = data;
    renderCanvas(state, content);
    renderExecLive(state, content);
    if (state.selectedNodeId) renderConfigPanel(state, content);
}

function renderExecLive(state, content) {
    const panel = document.getElementById("exec-panel");
    const ex = state.execution;
    if (!ex) return;
    const data = ex.data;
    const nodeRows = (data && data.node_executions) || [];
    panel.innerHTML = `
        <div class="exec-panel-tabs">
            <div class="exec-tab active">Live Execution ${statusPill(ex.status || "running")}</div>
            <div class="spacer" style="flex:1;"></div>
            ${(ex.status === "queued" || ex.status === "running") ? `<button class="btn btn-sm btn-danger" id="exec-cancel-btn" style="margin:6px 10px;">Cancel</button>` : `<a class="btn btn-sm" href="#/execution/${ex.id}" style="margin:6px 10px;">Full Details</a>`}
        </div>
        <div class="exec-panel-body">
            <div class="table-wrap"><table>
                <thead><tr><th>Node</th><th>Status</th><th>Duration</th><th>Info</th></tr></thead>
                <tbody>${nodeRows.length ? nodeRows.map(n => `
                    <tr><td>${escapeHtml(n.node_name || n.node_id)}</td><td>${statusPill(n.status)}</td><td>${fmtDuration(n.duration_ms)}</td>
                    <td>${n.error ? `<span style="color:var(--danger);">${escapeHtml(n.error.message || "")}</span>` : (n.provider_used ? `via ${escapeHtml(n.provider_used)}${n.fallback_used ? " (fallback)" : ""}` : "")}</td></tr>
                `).join("") : `<tr class="empty-row"><td colspan="4">Starting…</td></tr>`}
                </tbody>
            </table></div>
        </div>
    `;
    const cancelBtn = document.getElementById("exec-cancel-btn");
    if (cancelBtn) cancelBtn.addEventListener("click", async () => {
        try { await API.post(`/api/executions/${ex.id}/cancel`); toast("Cancellation requested.", "warning"); } catch (e) { toast(e.message, "error"); }
    });
}
