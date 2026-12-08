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
        return [] if self.row is None else [self.row]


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
    from app.api import admin_users

    async def fake_access():
        return None

    monkeypatch.setattr(admin_users, "_ATTEMPTS", admin_users.deque())
    app.dependency_overrides[admin_users.require_players_access] = fake_access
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
            {"staked": 600, "played": 3},
        ]
    )
    with patch("app.api.admin_users.get_conn", lambda: FakeCtx(conn)):
        res = admin_client.get("/admin/users/summary")
    assert res.status_code == 200
    assert res.json() == {
        "users": 3,
        "joined_24h": 1,
        "gold": 900,
        "copper": 40,
        "staked_24h": 600,
        "played_24h": 3,
    }


def test_invalid_segment_is_ignored():
    from app.api.admin_users import _params

    assert _params("x", "root", 10, 0)["segment"] == ""
    assert _params("x", "veteran", 10, 0)["segment"] == "veteran"


def session_client(monkeypatch, password: str):
    from app.api import admin_users
    from app.config import settings

    monkeypatch.setattr(settings, "admin_players_password", password)
    monkeypatch.setattr(admin_users, "_ATTEMPTS", admin_users.deque())
    return TestClient(app)


def test_password_session_issues_players_token(monkeypatch):
    from app.auth import players

    client = session_client(monkeypatch, "correct horse battery")
    assert client.post("/admin/users/session", json={"password": "nope"}).status_code == 401
    res = client.post("/admin/users/session", json={"password": "correct horse battery"})
    assert res.status_code == 200
    assert res.json()["expires_in"] == players.TTL_SECONDS
    assert players.verify(res.json()["access_token"])


def test_password_session_disabled_without_secret(monkeypatch):
    client = session_client(monkeypatch, "")
    res = client.post("/admin/users/session", json={"password": "anything"})
    assert res.status_code == 503


def test_password_attempts_are_throttled(monkeypatch):
    client = session_client(monkeypatch, "correct horse battery")
    for _ in range(10):
        assert client.post("/admin/users/session", json={"password": "bad"}).status_code == 401
    assert (
        client.post("/admin/users/session", json={"password": "correct horse battery"}).status_code
        == 429
    )


def test_players_token_grants_only_players_routes(monkeypatch):
    from app.auth import players

    monkeypatch.setattr(players.settings, "admin_players_password", "correct horse battery")
    conn = FakeConn([{"c": 0}, None])
    token = players.issue()
    client = TestClient(app)
    headers = {"Authorization": "Bearer " + token}
    with patch("app.api.admin_users.get_conn", lambda: FakeCtx(conn)):
        assert client.get("/admin/users", headers=headers).status_code == 200
    # Тот же токен не открывает остальную админку (обычный JWT-путь).
    assert client.get("/admin/ledger/reconcile", headers=headers).status_code == 401


def test_expired_or_forged_players_token_is_rejected(monkeypatch):
    from app.auth import players

    monkeypatch.setattr(players.settings, "admin_players_password", "correct horse battery")
    good = players.issue()
    assert players.verify(good)
    assert not players.verify(good[:-2] + ("AA" if good[-2:] != "AA" else "BB"))
    assert not players.verify("")


def test_credit_request_validation():
    from app.api.admin_users import CreditRequest

    assert CreditRequest(target="@artem", amount=10, currency="gold", idempotency_key="abc12345")
    for bad in (
        {"amount": 0},
        {"amount": 1_000_001},
        {"currency": "diamonds"},
        {"idempotency_key": "short"},
        {"idempotency_key": "bad key!"},
        {"target": ""},
    ):
        body = {"target": "@artem", "amount": 10, "currency": "gold", "idempotency_key": "abc12345"}
        body.update(bad)
        with pytest.raises(ValueError):
            CreditRequest(**body)
