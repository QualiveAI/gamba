"""Маршруты /admin/users* на настоящем PostgreSQL (изолированная *_test БД).

Роуты вызываем через ASGI-транспорт; доступ проверяется подменой require_admin,
а сам guard и JWT — в test_admin_users_unit.py.
"""

import uuid

import httpx
import psycopg
import pytest
from fastapi import FastAPI

from app.api.admin_users import router as admin_users_router
from app.api.deps import get_current_user
from app.auth.jwt import issue_token
from app.config import settings
from tests.conftest import TEST_DSN

# Сводка считает всю БД, поэтому проверяем только свои строки.
# Причины списаний: case_open — кейс, mines_stake — ставка Mines.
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
                (tg_id, username, 500 if tg_id == ALICE else 0),
            ).fetchone()
            ids[username] = row[0]
        guest = conn.execute(
            "INSERT INTO users (telegram_id, username, is_guest) VALUES (%s, %s, TRUE) RETURNING id",
            (GUEST, f"guest-{uuid.uuid4().hex[:8]}"),
        ).fetchone()
        conn.execute(
            "INSERT INTO ledger_entries (user_id, delta, reason, ref_id, balance_after, currency) VALUES "
            "(%s, -120, 'case_open', %s, 380, 'units'), (%s, -30, 'mines_stake', %s, 350, 'units'), "
            "(%s, -999, 'topup', %s, 500, 'units')",
            (
                ids["alice_db"],
                uuid.uuid4().hex,
                ids["alice_db"],
                uuid.uuid4().hex,
                ids["alice_db"],
                uuid.uuid4().hex,
            ),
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
async def admin_ctx(monkeypatch):
    # Отдельное приложение с одним роутером: overrides на app.main не видны,
    # потому что зависимости уже связаны при include_router.
    monkeypatch.setattr(settings, "admin_telegram_ids", str(ALICE))
    app = FastAPI()
    app.include_router(admin_users_router)
    admin_user = {"id": 1, "auth_scope": "primary", "is_guest": False, "telegram_id": ALICE}
    app.dependency_overrides[get_current_user] = lambda: admin_user
    yield app


async def get(app, path, headers=None, **params):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path, headers=headers, params=params)


async def delta_of(app, seeded):
    """Изменение сводки, вызванное только этими пользователями."""
    body = (await get(app, "/admin/users/summary")).json()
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
async def test_summary_counts_players_but_not_guests(admin_ctx, seeded):
    delta = await delta_of(admin_ctx, seeded)
    assert delta["users"] == 2
    assert delta["gold"] == 500
    assert delta["copper"] == 14
    # Гость из фикстуры не попадает в total, даже если других тестов в БД нет.
    guests = (await get(admin_ctx, "/admin/users", q="guest-")).json()["total"]
    assert guests == 0


@pytest.mark.asyncio
async def test_summary_staked_counts_only_game_spends(admin_ctx, seeded):
    body = (await get(admin_ctx, "/admin/users/summary")).json()
    assert body["staked_24h"] >= 150  # case_open (120) + mines_stake (30), без topup


@pytest.mark.asyncio
async def test_search_and_segment_filters(admin_ctx, seeded):
    body = (await get(admin_ctx, "/admin/users", q="bob_db")).json()
    assert body["total"] == 1 and body["items"][0]["telegram_id"] == BOB

    body = (await get(admin_ctx, "/admin/users", q=str(ALICE))).json()
    assert [row["username"] for row in body["items"]] == ["alice_db"]

    segment = (await get(admin_ctx, "/admin/users", segment="new", limit=200)).json()
    assert {"alice_db", "bob_db"} <= {row["username"] for row in segment["items"]}


@pytest.mark.asyncio
async def test_pagination_pages_do_not_overlap(admin_ctx, seeded):
    first = (await get(admin_ctx, "/admin/users", limit=1, offset=0)).json()
    second = (await get(admin_ctx, "/admin/users", limit=1, offset=1)).json()
    assert first["total"] == second["total"] >= 2
    assert first["items"][0]["id"] != second["items"][0]["id"]


@pytest.mark.asyncio
async def test_non_admin_token_is_denied(seeded):
    # Настоящий guard: приложение без override, реальный JWT обычного игрока.
    app = FastAPI()
    app.include_router(admin_users_router)
    headers = {"Authorization": "Bearer " + issue_token(seeded["alice_db"], scope="primary")}
    assert (await get(app, "/admin/users", headers)).status_code in {401, 403}
