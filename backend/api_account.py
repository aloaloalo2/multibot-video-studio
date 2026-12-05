"""The studio's VideoKey account: GET /api/account, POST /api/account/login and /api/account/logout (5 December 2026)."""
from __future__ import annotations

import account
import routes


@routes.get(r"/api/account")
def state(h, m, query):
    return h.json_response(account.status())


@routes.post(r"/api/account/login")
def login(h, m, body):
    return h.json_response(account.login(body.get("email"), body.get("password")))


@routes.post(r"/api/account/refresh")
def check(h, m, body):
    account.refresh()
    return h.json_response(account.status())


@routes.post(r"/api/account/logout")
def logout(h, m, body):
    return h.json_response(account.logout())
