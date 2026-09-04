"""
FlowForge AI - Directed graph representation for workflows.

Implements real graph algorithms: deterministic cycle detection (DFS
coloring) and topological sorting (Kahn's algorithm). Canvas x/y
coordinates are NEVER consulted here -- only edges determine execution
order and dependency relationships.
"""
from __future__ import annotations

from dataclasses import dataclass

from schemas import EdgeDef, NodeDef


class CycleError(Exception):
    def __init__(self, cycle_nodes: list[str]):
        self.cycle_nodes = cycle_nodes
        super().__init__("Workflow contains a circular dependency.")


@dataclass
class Edge:
    id: str
    source_node: str
    source_port: str
    target_node: str
    target_port: str


class WorkflowGraph:
    def __init__(self, nodes: list[NodeDef], edges: list[EdgeDef]):
        self.nodes: dict[str, NodeDef] = {n.id: n for n in nodes}
        self.edges: list[Edge] = [
            Edge(e.id, e.source_node, e.source_port, e.target_node, e.target_port) for e in edges
        ]
        self._out: dict[str, list[Edge]] = {nid: [] for nid in self.nodes}
        self._in: dict[str, list[Edge]] = {nid: [] for nid in self.nodes}
        for e in self.edges:
            if e.source_node in self._out:
                self._out[e.source_node].append(e)
            if e.target_node in self._in:
                self._in[e.target_node].append(e)

    def outgoing(self, node_id: str) -> list[Edge]:
        return self._out.get(node_id, [])

    def incoming(self, node_id: str) -> list[Edge]:
        return self._in.get(node_id, [])

    def dependencies(self, node_id: str) -> list[str]:
        """Unique upstream node ids that this node directly depends on."""
        seen: list[str] = []
        for e in self.incoming(node_id):
            if e.source_node not in seen:
                seen.append(e.source_node)
        return seen

    def dependents(self, node_id: str) -> list[str]:
        seen: list[str] = []
        for e in self.outgoing(node_id):
            if e.target_node not in seen:
                seen.append(e.target_node)
        return seen

    def roots(self) -> list[str]:
        """Nodes with no incoming edges (typically trigger nodes)."""
        return [nid for nid in self.nodes if not self._in.get(nid)]

    def detect_cycle(self) -> list[str] | None:
        """DFS-based cycle detection with 3-colour marking. Deterministic
        because we always iterate nodes/edges in insertion order."""
        WHITE, GRAY, BLACK = 0, 1, 2
        color: dict[str, int] = {nid: WHITE for nid in self.nodes}
        parent: dict[str, str | None] = {nid: None for nid in self.nodes}

        for start in self.nodes:
            if color[start] != WHITE:
                continue
            stack = [(start, iter(self.dependents(start)))]
            color[start] = GRAY
            while stack:
                node, it = stack[-1]
                advanced = False
                for nxt in it:
                    if color[nxt] == WHITE:
                        color[nxt] = GRAY
                        parent[nxt] = node
                        stack.append((nxt, iter(self.dependents(nxt))))
                        advanced = True
                        break
                    if color[nxt] == GRAY:
                        # found a cycle - walk back via parent pointers
                        cycle = [nxt, node]
                        cur = node
                        while parent[cur] is not None and parent[cur] != nxt:
                            cur = parent[cur]
                            cycle.append(cur)
                        cycle.append(nxt)
                        cycle.reverse()
                        return cycle
                if not advanced:
                    color[node] = BLACK
                    stack.pop()
        return None

    def topological_order(self) -> list[str]:
        """Kahn's algorithm. Raises CycleError if the graph is not a DAG.
        Ties are broken by insertion order for determinism."""
        cycle = self.detect_cycle()
        if cycle:
            raise CycleError(cycle)

        in_degree = {nid: len(self.dependencies(nid)) for nid in self.nodes}
        ready = [nid for nid in self.nodes if in_degree[nid] == 0]
        order: list[str] = []
        visited_edges: set[str] = set()

        while ready:
            ready.sort(key=lambda nid: list(self.nodes.keys()).index(nid))
            current = ready.pop(0)
            order.append(current)
            for e in self.outgoing(current):
                key = e.id
                if key in visited_edges:
                    continue
                visited_edges.add(key)
                in_degree[e.target_node] -= 1
                if in_degree[e.target_node] == 0:
                    ready.append(e.target_node)

        if len(order) != len(self.nodes):
            remaining = [n for n in self.nodes if n not in order]
            raise CycleError(remaining)
        return order

    def execution_layers(self) -> list[list[str]]:
        """Group the topological order into layers that can run in
        parallel: a node's layer is one greater than the max layer of its
        dependencies. Used by the engine to fan out asyncio tasks."""
        order = self.topological_order()
        layer_of: dict[str, int] = {}
        for nid in order:
            deps = self.dependencies(nid)
            layer_of[nid] = 0 if not deps else max(layer_of[d] for d in deps) + 1

        layers: dict[int, list[str]] = {}
        for nid in order:
            layers.setdefault(layer_of[nid], []).append(nid)
        return [layers[k] for k in sorted(layers.keys())]
