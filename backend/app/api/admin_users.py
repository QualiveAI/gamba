"""Просмотр игроков для админки: только чтение, без раскрытия секретов и платёжных данных."""

from fastapi import APIRouter, Depends, Query

from app.api.deps import require_admin
from app.db import get_conn

# Корень роутера — полный путь: у FastAPI бэкенда нет префикса /api.
router = APIRouter(tags=["admin"])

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
    admin=Depends(require_admin),  # noqa: B008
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
async def users_summary(admin=Depends(require_admin)):  # noqa: B008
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
