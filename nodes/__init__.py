"""
FlowForge AI - Node package.

Importing this package registers every built-in node type with the
central NodeRegistry (engine/registry.py). app.py imports this package
once at startup, before validation or execution can occur.
"""
from nodes import (
    ai_nodes,
    data_nodes,
    http_nodes,
    logic_nodes,
    storage_nodes,
    triggers,
    utility_nodes,
)

_MODULES = [triggers, data_nodes, logic_nodes, ai_nodes, http_nodes, storage_nodes, utility_nodes]


def register_all_nodes() -> None:
    for module in _MODULES:
        module.register()
