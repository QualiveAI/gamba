"""Маршруты /admin/users* на настоящем PostgreSQL (изолированная *_test БД).

Роуты вызываем через ASGI-транспорт с настоящим парольным доступом (сессия
/players → токен), а guard и JWT отдельно покрыты в test_admin_users_unit.py.
"""

import uuid

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from app.api.admin_users import router as admin_users_router
from app.auth import players
from app.config import settings
from tests.conftest import TEST_DSN

PASSWORD = "test-players-password"

# Сводка считает всю БД, поэтому проверяем только свои строки.
ALICE = 777000101
BOB = 777000102
GUEST = 777000103


@pytest.fixture()
def seeded():
    with psycopg.connect(TEST_DSN) as conn:
        conn.execute(
            "DELETE FROM ledger_entries WHERE user_id IN (SELECT id FROM users WHERE telegram_id = ANY(%s))",
            ([ALICE, BOB, GUEST],),
        )
        conn.execute("DELETE FROM users WHERE telegram_id = ANY(%s)", ([ALICE, BOB, GUEST],))
        ids = {}
        for tg_id, username in ((ALICE, "alice_db"), (BOB, "bob_db")):
            row = conn.execute(
                "INSERT INTO users (telegram_id, username, balance_units, balance_freebets) "
                "VALUES (%s, %s, %s, 7) RETURNING id",
                (tg_id, username, 850 if tg_id == ALICE else 0),
            ).fetchone()
            ids[username] = row[0]
        guest = conn.execute(
            "INSERT INTO users (telegram_id, username, is_guest) VALUES (%s, %s, TRUE) RETURNING id",
            (GUEST, f"guest-{uuid.uuid4().hex[:8]}"),
        ).fetchone()
        # Баланс обязан совпадать с суммой журнала (ledger invariant), поэтому
        # стартовые монеты тоже записаны проводкой. topup не считается ставкой.
        entries = [
            (1000, "topup", "units", 1000),
            (-120, "case_open", "units", 880),
            (-30, "mines_stake", "units", 850),
            (7, "topup", "freebets", 7),
        ]
        for delta, reason, currency, after in entries:
            conn.execute(
                "INSERT INTO ledger_entries (user_id, delta, reason, ref_id, balance_after, currency) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (ids["alice_db"], delta, reason, uuid.uuid4().hex, after, currency),
            )
        conn.commit()  # psycopg в автокоммите False: без фиксации данные не видны
        yield {**ids, "guest": guest[0]}
        conn.execute(
            "DELETE FROM ledger_entries WHERE user_id IN (%s, %s, %s)",
            (ids["alice_db"], ids["bob_db"], guest[0]),
        )
        conn.execute("DELETE FROM users WHERE telegram_id = ANY(%s)", ([ALICE, BOB, GUEST],))
        conn.commit()


@pytest.fixture()
def admin(monkeypatch):
    # Отдельное приложение с одним роутером: вход по паролю, как на странице.
    monkeypatch.setattr(settings, "admin_players_password", PASSWORD)
    app = FastAPI()
    app.include_router(admin_users_router)
    return app


@pytest.fixture()
def headers(admin):
    return {"Authorization": "Bearer " + players.issue()}


async def get(app, path, headers=None, **params):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, headers=headers, params=params)


async def delta_of(app, headers, seeded):
    """Изменение сводки, вызванное только этими пользователями."""
    body = (await get(app, "/admin/users/summary", headers)).json()
    ids = (seeded["alice_db"], seeded["bob_db"])
    with psycopg.connect(TEST_DSN) as conn:
        mine = (
            conn.execute(
                "SELECT count(*) FROM users WHERE id = ANY(%s) AND NOT is_guest", (list(ids),)
            ).fetchone()[0],
            conn.execute(
                "SELECT coalesce(sum(balance_units), 0) FROM users WHERE id = ANY(%s) AND NOT is_guest",
                (list(ids),),
            ).fetchone()[0],
            conn.execute(
                "SELECT coalesce(sum(balance_freebets), 0) FROM users WHERE id = ANY(%s) AND NOT is_guest",
                (list(ids),),
            ).fetchone()[0],
        )
    return {"users": mine[0], "gold": mine[1], "copper": mine[2], "total_users": body["users"]}


@pytest.mark.asyncio
async def test_summary_counts_players_but_not_guests(admin, headers, seeded):
    delta = await delta_of(admin, headers, seeded)
    assert delta["users"] == 2
    assert delta["gold"] == 850
    assert delta["copper"] == 14
    # Гость из фикстуры не попадает в total, даже если других тестов в БД нет.
    guests = (await get(admin, "/admin/users", headers, q="guest-")).json()["total"]
    assert guests == 0


@pytest.mark.asyncio
async def test_summary_staked_counts_only_game_spends(admin, headers, seeded):
    body = (await get(admin, "/admin/users/summary", headers)).json()
    assert body["staked_24h"] >= 150  # case_open (120) + mines_stake (30), без topup


@pytest.mark.asyncio
async def test_search_and_segment_filters(admin, headers, seeded):
    body = (await get(admin, "/admin/users", headers, q="bob_db")).json()
    assert body["total"] == 1 and body["items"][0]["telegram_id"] == BOB

    body = (await get(admin, "/admin/users", headers, q=str(ALICE))).json()
    assert [row["username"] for row in body["items"]] == ["alice_db"]

    segment = (await get(admin, "/admin/users", headers, segment="new", limit=200)).json()
    assert {"alice_db", "bob_db"} <= {row["username"] for row in segment["items"]}


@pytest.mark.asyncio
async def test_pagination_pages_do_not_overlap(admin, headers, seeded):
    first = (await get(admin, "/admin/users", headers, limit=1, offset=0)).json()
    second = (await get(admin, "/admin/users", headers, limit=1, offset=1)).json()
    assert first["total"] == second["total"] >= 2
    assert first["items"][0]["id"] != second["items"][0]["id"]


@pytest.mark.asyncio
async def test_without_token_is_denied(admin, seeded):
    assert (await get(admin, "/admin/users")).status_code == 401
    wrong = {"Authorization": "Bearer not-a-players-token"}
    assert (await get(admin, "/admin/users", wrong)).status_code == 401


async def credit(admin, headers, **body):
    request = {
        "target": str(ALICE),
        "amount": 100,
        "currency": "gold",
        "idempotency_key": "key-0001",
    }
    request.update(body)
    transport = httpx.ASGITransport(app=admin)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.post("/admin/users/credit", json=request, headers=headers)


@pytest.mark.asyncio
async def test_credit_adds_currency_once_per_key(admin, headers, seeded):
    first = await credit(admin, headers, idempotency_key="credit-once")
    assert first.status_code == 200, first.text
    assert first.json()["credits"] == 100 and first.json()["duplicate"] is False
    assert first.json()["balance_units"] == 950

    again = await credit(admin, headers, idempotency_key="credit-once")
    assert again.status_code == 200
    assert again.json()["duplicate"] is True and again.json()["balance_units"] == 950

    copper = await credit(
        admin, headers, currency="copper", amount=7, idempotency_key="credit-copper"
    )
    assert copper.json()["balance_freebets"] == 14  # 7 стартовых + 7

    with psycopg.connect(TEST_DSN) as conn:
        rows = conn.execute(
            "SELECT currency, delta FROM ledger_entries WHERE user_id = %s AND reason = 'admin_credit' "
            "ORDER BY id",
            (seeded["alice_db"],),
        ).fetchall()
    assert rows == [("units", 100), ("freebets", 7)]


@pytest.mark.asyncio
async def test_credit_rejects_unknown_guest_and_bad_amount(admin, headers, seeded):
    missing = await credit(admin, headers, target="@nobody_here")
    assert missing.status_code == 404
    guest = await credit(admin, headers, target=str(seeded["guest"]))
    assert guest.status_code == 404
    bad = await credit(admin, headers, amount=0)
    assert bad.status_code == 422
    # Медь/золото ограничены: без токена начислять нельзя.
    assert (await credit(admin, {}, idempotency_key="no-token-key")).status_code == 401
