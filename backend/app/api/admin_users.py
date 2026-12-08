"""Просмотр игроков для админки: только чтение, без раскрытия секретов и платёжных данных."""

import time
from collections import deque

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from pydantic import BaseModel, Field

from app.api.deps import get_current_user, require_admin
from app.auth import players
from app.db import get_conn

# Корень роутера — полный путь: у FastAPI бэкенда нет префикса /api.
router = APIRouter(tags=["admin"])


class PlayersSessionRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


# Неудачные попытки пароля ограничены по времени: одна общая корзина на процесс,
# потому что за Pages-прокси все запросы приходят с одного адреса.
_ATTEMPTS: deque[float] = deque()
_ATTEMPT_WINDOW = 600.0
_ATTEMPT_LIMIT = 10


def _throttled() -> bool:
    now = time.monotonic()
    while _ATTEMPTS and now - _ATTEMPTS[0] > _ATTEMPT_WINDOW:
        _ATTEMPTS.popleft()
    return len(_ATTEMPTS) >= _ATTEMPT_LIMIT


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        return ""
    return authorization.split(" ", 1)[1].strip()


async def require_players_access(
    authorization: str | None = Header(default=None),  # noqa: B008
):
    """Доступ к /admin/users*: токен страницы по паролю либо обычный админ из Telegram."""
    token = _bearer(authorization)
    if token and players.verify(token):
        return
    user = await get_current_user(authorization)
    await require_admin(user)


@router.post("/admin/users/session")
async def players_session(body: PlayersSessionRequest, request: Request):  # noqa: B008
    if not players.configured():
        raise HTTPException(status_code=503, detail="players_password_disabled")
    if _throttled():
        raise HTTPException(status_code=429, detail="too_many_attempts")
    if not players.password_matches(body.password):
        _ATTEMPTS.append(time.monotonic())
        raise HTTPException(status_code=401, detail="wrong_password")
    return {"access_token": players.issue(), "expires_in": players.TTL_SECONDS}


# Один срез для счётчика и выборки: LIMIT/OFFSET считаются по тому же фильтру.
_WHERE = """
FROM users u
WHERE u.is_guest = FALSE
  AND (%(q)s = '' OR lower(coalesce(u.username, '')) LIKE %(like)s
       OR lower(coalesce(u.roblox_username, '')) LIKE %(like)s
       OR cast(u.telegram_id AS text) LIKE %(like)s
       OR cast(u.id AS text) = %(q)s)
  AND (%(segment)s = '' OR u.segment = %(segment)s)
"""

_COLUMNS = (
    "u.id, u.telegram_id, u.username, u.roblox_username, u.balance_units, "
    "u.balance_freebets, u.segment, u.region, u.first_deposit_at, u.created_at"
)


def _params(q: str, segment: str, limit: int, offset: int) -> dict:
    query = q.strip()[:64]
    return {
        "q": query,
        "like": f"%{query}%",
        "segment": segment if segment in {"new", "active", "veteran"} else "",
        "limit": limit,
        "offset": offset,
    }


@router.get("/admin/users")
async def list_users(
    q: str = "",
    segment: str = "",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    access=Depends(require_players_access),  # noqa: B008
):
    params = _params(q, segment, limit, offset)
    async with get_conn() as conn:
        total = await (await conn.execute("SELECT count(*) AS c " + _WHERE, params)).fetchone()
        rows = await (
            await conn.execute(
                f"SELECT {_COLUMNS} {_WHERE} ORDER BY u.id DESC LIMIT %(limit)s OFFSET %(offset)s",
                params,
            )
        ).fetchall()
    return {
        "total": int(total["c"]),
        "limit": limit,
        "offset": offset,
        "items": [dict(row) for row in rows],
    }


@router.get("/admin/users/summary")
async def users_summary(access=Depends(require_players_access)):  # noqa: B008
    """Сводка: всего игроков, новые за сутки, сумма балансов, ставки за сутки."""
    async with get_conn() as conn:
        users = await (
            await conn.execute(
                "SELECT count(*) AS users, "
                "count(*) FILTER (WHERE created_at > now() - interval '24 hours') AS joined_24h, "
                "coalesce(sum(balance_units), 0) AS gold, "
                "coalesce(sum(balance_freebets), 0) AS copper "
                "FROM users WHERE is_guest = FALSE"
            )
        ).fetchone()
        bets = await (
            await conn.execute(
                "SELECT coalesce(-sum(delta), 0) AS staked FROM ledger_entries "
                "WHERE currency = 'units' AND reason IN ('case_open', 'mines_stake') "
                "AND created_at > now() - interval '24 hours'"
            )
        ).fetchone()
    return dict(users) | {"staked_24h": int(bets["staked"])}
