"""A small route table for the studio server.

Each route is a regular expression matched whole against the request path and a function
``fn(handler, match, data)``: ``data`` is the parsed query for GET and the JSON body for the rest.
Topic modules (``api_*.py``) register their routes on import; ``app.Handler`` asks ``dispatch``
first and falls back to its own chain for the routes not moved yet (stage 1 of the clean-up,
4 December 2026).
"""
from __future__ import annotations

import re

ROUTES: dict[str, list] = {"GET": [], "POST": [], "PATCH": [], "DELETE": []}


def route(method: str, pattern: str):
    compiled = re.compile(pattern)

    def register(fn):
        ROUTES[method].append((compiled, fn))
        return fn
    return register


def get(pattern: str):
    return route("GET", pattern)


def post(pattern: str):
    return route("POST", pattern)


def patch(pattern: str):
    return route("PATCH", pattern)


def delete(pattern: str):
    return route("DELETE", pattern)


NOT_FOUND = object()


def dispatch(method: str, handler, path: str, data):
    """Run the first route of ``method`` that matches ``path`` and give back what it returned (the handler's answer
    helpers return None, test doubles return the data); ``NOT_FOUND`` when no route matches."""
    for compiled, fn in ROUTES.get(method, ()):
        match = compiled.fullmatch(path)
        if match:
            return fn(handler, match, data)
    return NOT_FOUND


def send_bytes(handler, raw: bytes, kind: str, cache: str) -> None:
    handler.send_response(200)
    handler.send_header("Content-Type", kind)
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", cache)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(raw)
