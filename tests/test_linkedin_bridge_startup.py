"""Regression tests for the HTTP-only LinkedIn bridge server startup."""

from __future__ import annotations

import ast
from pathlib import Path


def test_linkedin_bridge_disables_uvicorn_websocket_protocol():
    repository_root = Path(__file__).resolve().parents[1]
    source = (repository_root / "LinkedInBridge" / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    uvicorn_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "run"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "uvicorn"
    ]

    assert len(uvicorn_calls) == 1, "Expected exactly one Uvicorn startup call."
    keyword_values = {
        item.arg: item.value
        for item in uvicorn_calls[0].keywords
        if item.arg is not None
    }
    assert isinstance(keyword_values.get("ws"), ast.Constant)
    assert keyword_values["ws"].value == "none"


def test_linkedin_bridge_exposes_http_routes_not_websocket_routes():
    repository_root = Path(__file__).resolve().parents[1]
    source = (repository_root / "LinkedInBridge" / "app.py").read_text(encoding="utf-8")
    tree = ast.parse(source)

    decorators = [
        decorator
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        for decorator in node.decorator_list
    ]
    route_calls = [
        decorator for decorator in decorators
        if isinstance(decorator, ast.Call)
        and isinstance(decorator.func, ast.Attribute)
        and isinstance(decorator.func.value, ast.Name)
        and decorator.func.value.id == "app"
    ]

    route_names = [decorator.func.attr for decorator in route_calls]
    assert "get" in route_names
    assert "post" in route_names
    assert "websocket" not in route_names

def test_uvicorn_http_only_configuration_does_not_load_websocket_protocol():
    import uvicorn

    async def http_app(scope, receive, send):
        return None

    config = uvicorn.Config(http_app, host="127.0.0.1", port=0, ws="none")
    config.load()

    assert config.ws_protocol_class is None
