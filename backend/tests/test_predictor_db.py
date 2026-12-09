"""Подписка Predictor на настоящем PostgreSQL: покупка за монеты и выдача доступа."""

import uuid

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from app.api import predictor
from app.api.deps import get_current_user
from tests.conftest import TEST_DSN

PLAYER = 777000301


@pytest.fixture()
def player():
    with psycopg.connect(TEST_DSN) as conn:
        conn.execute(
            "DELETE FROM user_subscriptions WHERE user_id IN (SELECT id FROM users WHERE telegram_id = %s)",
            (PLAYER,),
        )
        conn.execute(
            "DELETE FROM ledger_entries WHERE user_id IN (SELECT id FROM users WHERE telegram_id = %s)",
            (PLAYER,),
        )
        conn.execute("DELETE FROM users WHERE telegram_id = %s", (PLAYER,))
        user_id = conn.execute(
            "INSERT INTO users (telegram_id, username) VALUES (%s, %s) RETURNING id",
            (PLAYER, "predictor_db"),
        ).fetchone()[0]
        # Баланс обязан совпадать с журналом (ledger invariant).
        conn.execute(
            "INSERT INTO ledger_entries (user_id, delta, reason, ref_id, balance_after, currency) "
            "VALUES (%s, 1000, 'topup', %s, 1000, 'units')",
            (user_id, uuid.uuid4().hex),
        )
        conn.execute("UPDATE users SET balance_units = 1000 WHERE id = %s", (user_id,))
        conn.commit()
        yield user_id
        conn.execute("DELETE FROM user_subscriptions WHERE user_id = %s", (user_id,))
        conn.execute("DELETE FROM ledger_entries WHERE user_id = %s", (user_id,))
        conn.execute("DELETE FROM users WHERE id = %s", (user_id,))
        conn.commit()


@pytest.fixture()
def app(player):
    app = FastAPI()
    app.include_router(predictor.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": player}
    predictor.configure_predictor_transport(
        httpx.MockTransport(lambda r: httpx.Response(200, json={"ok": True}))
    )
    yield app
    predictor.configure_predictor_transport(None)


async def call(app, method: str, path: str, **kwargs):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


def balance(user_id: int) -> int:
    with psycopg.connect(TEST_DSN) as conn:
        return conn.execute("SELECT balance_units FROM users WHERE id = %s", (user_id,)).fetchone()[
            0
        ]


@pytest.mark.asyncio
async def test_no_subscription_no_access_then_buy_extends_and_is_idempotent(app, player):
    assert (await call(app, "POST", "/predictor/shell", json={"cups": 4})).status_code == 403

    bought = await call(
        app, "POST", "/predictor/subscribe", json={"idempotency_key": "sub-key-0001"}
    )
    assert bought.status_code == 200, bought.text
    assert bought.json()["active"] is True and bought.json()["charged"] is True
    assert balance(player) == 500  # 1000 - 500

    assert (await call(app, "POST", "/predictor/shell", json={"cups": 4})).status_code == 200

    repeat = await call(
        app, "POST", "/predictor/subscribe", json={"idempotency_key": "sub-key-0001"}
    )
    assert repeat.json()["charged"] is False and balance(player) == 500

    second = await call(
        app, "POST", "/predictor/subscribe", json={"idempotency_key": "sub-key-0002"}
    )
    assert second.json()["charged"] is True and balance(player) == 0

    broke = await call(
        app, "POST", "/predictor/subscribe", json={"idempotency_key": "sub-key-0003"}
    )
    assert broke.status_code == 402
    assert balance(player) == 0

    with psycopg.connect(TEST_DSN) as conn:
        rows = conn.execute(
            "SELECT count(*) FROM user_subscriptions WHERE user_id = %s AND active AND ends_at > now()",
            (player,),
        ).fetchone()[0]
    assert rows >= 1
