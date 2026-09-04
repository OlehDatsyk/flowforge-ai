"""
Unit tests for the core engine: graph algorithms and the expression
resolver. These don't need the FastAPI app or a database.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from engine.expressions import ExpressionError, resolve_string, resolve_value
from engine.graph import CycleError, WorkflowGraph
from schemas import EdgeDef, NodeDef


def _n(id):
    return NodeDef(id=id, type="debug_log", name=id, position={"x": 0, "y": 0}, config={})


def _e(id, src, tgt, sport="out", tport="in"):
    return EdgeDef(id=id, source_node=src, source_port=sport, target_node=tgt, target_port=tport)


def test_linear_topological_order():
    nodes = [_n("A"), _n("B"), _n("C")]
    edges = [_e("e1", "A", "B"), _e("e2", "B", "C")]
    g = WorkflowGraph(nodes, edges)
    assert g.topological_order() == ["A", "B", "C"]


def test_diamond_layers_allow_parallel_branches():
    nodes = [_n("A"), _n("B"), _n("C"), _n("D")]
    edges = [_e("e1", "A", "B"), _e("e2", "A", "C"), _e("e3", "B", "D"), _e("e4", "C", "D")]
    g = WorkflowGraph(nodes, edges)
    layers = g.execution_layers()
    assert layers[0] == ["A"]
    assert set(layers[1]) == {"B", "C"}
    assert layers[2] == ["D"]


def test_cycle_detected():
    nodes = [_n("A"), _n("B"), _n("C")]
    edges = [_e("e1", "A", "B"), _e("e2", "B", "C"), _e("e3", "C", "A")]
    g = WorkflowGraph(nodes, edges)
    cycle = g.detect_cycle()
    assert cycle is not None
    with pytest.raises(CycleError):
        g.topological_order()


def test_expression_resolves_nested_path():
    scope = {"nodes": {"A": {"output": {"customer": {"email": "test@example.com"}}}}}
    result = resolve_string("{{nodes.A.output.customer.email}}", scope)
    assert result == "test@example.com"


def test_expression_returns_native_type_for_whole_string():
    scope = {"trigger": {"body": {"priority": 9}}}
    result = resolve_string("{{trigger.body.priority}}", scope)
    assert result == 9
    assert isinstance(result, int)


def test_expression_unknown_root_rejected():
    with pytest.raises(ExpressionError):
        resolve_string("{{os.environ}}", {"trigger": {}})


def test_expression_missing_key_raises():
    with pytest.raises(ExpressionError):
        resolve_string("{{trigger.body.missing}}", {"trigger": {"body": {}}})


def test_resolve_value_recurses_into_dict_and_list():
    scope = {"variables": {"x": 5}}
    cfg = {"a": "{{variables.x}}", "b": ["{{variables.x}}", "static"]}
    out = resolve_value(cfg, scope)
    assert out == {"a": 5, "b": [5, "static"]}
