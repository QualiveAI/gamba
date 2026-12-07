from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app


class FakeCursor:
    def __init__(self, row):
        self.row = row

    async def fetchone(self):
        return self.row

    async def fetchall(self):
        return [self.row]


class FakeConn:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    async def execute(self, query, params=()):
        self.queries.append((query, params))
        return FakeCursor(self.rows.pop(0))


class FakeCtx:
    def __init__(self, conn):
        self.conn = conn

    async def __aenter__(self):
        return self.conn

    async def __aexit__(self, *exc):
        return False


@pytest.fixture()
def admin_client(monkeypatch):
    from app.api import deps

    async def fake_admin(user=None):
        return {"id": 1, "telegram_id": 5027592714, "auth_scope": "primary", "is_guest": False}

    app.dependency_overrides[deps.require_admin] = fake_admin
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_users_list_is_paginated_and_filtered(admin_client):
    conn = FakeConn(
        [
            {"c": 1},
            {
                "id": 7,
                "telegram_id": 5027592714,
                "username": "artem",
                "roblox_username": None,
                "balance_units": 5000,
                "balance_freebets": 50,
                "segment": "active",
                "region": None,
                "first_deposit_at": None,
                "created_at": "2026-12-01T00:00:00Z",
            },
        ]
    )
    monkeypatch_conn = patch("app.api.admin_users.get_conn", lambda: FakeCtx(conn))
    with monkeypatch_conn:
        res = admin_client.get("/admin/users?q=artem&segment=active&limit=10")
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 1 and len(body["items"]) == 1
    assert body["items"][0]["balance_units"] == 5000
    list_query, params = conn.queries[1]
    assert "u.is_guest = FALSE" in list_query
    assert params == {
        "q": "artem",
        "like": "%artem%",
        "segment": "active",
        "limit": 10,
        "offset": 0,
    }
    assert "mines_predictions" not in list_query


def test_users_summary_aggregates_balances(admin_client):
    conn = FakeConn(
        [
            {"users": 3, "joined_24h": 1, "gold": 900, "copper": 40},
            {"staked": 600},
        ]
    )
    with patch("app.api.admin_users.get_conn", lambda: FakeCtx(conn)):
        res = admin_client.get("/admin/users/summary")
    assert res.status_code == 200
    assert res.json() == {"users": 3, "joined_24h": 1, "gold": 900, "copper": 40, "staked_24h": 600}


def test_invalid_segment_is_ignored():
    from app.api.admin_users import _params

    assert _params("x", "root", 10, 0)["segment"] == ""
    assert _params("x", "veteran", 10, 0)["segment"] == "veteran"
