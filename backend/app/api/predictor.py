"""Predictor API: отдельный воркер математики, доступ только по активной подписке.

Сам сервис вероятностей живёт отдельным процессом (PREDICTOR_URL) и ничего не
знает о пользователях: подписку проверяет Windrop, он же проксирует запрос.
"""

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.config import settings
from app.db import get_conn
from app.predictor.access import purchase_subscription, subscription_state

router = APIRouter(prefix="/predictor", tags=["predictor"])

# Транспорт для тестов: настоящий httpx в тестах запрещён.
_transport: httpx.AsyncBaseTransport | None = None


def configure_predictor_transport(transport: httpx.AsyncBaseTransport | None) -> None:
    global _transport
    _transport = transport


async def _state(conn, user) -> dict:
    return await subscription_state(conn, user["id"])


async def require_subscription(conn, user) -> dict:
    state = await _state(conn, user)
    if not state["active"]:
        raise HTTPException(status_code=403, detail="predictor_subscription_required")
    return state


async def ask(path: str, payload: dict) -> dict:
    url = settings.predictor_url.rstrip("/") + path
    try:
        async with httpx.AsyncClient(timeout=5, transport=_transport) as client:
            res = await client.post(url, json=payload)
    except httpx.HTTPError:
        raise HTTPException(status_code=503, detail="predictor_unavailable") from None
    if res.status_code != 200:
        raise HTTPException(status_code=502, detail="predictor_bad_response")
    return res.json()


class SubscribeRequest(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")


class MinesRequest(BaseModel):
    grid_size: int = Field(default=25, ge=2, le=100)
    mine_count: int = Field(ge=1, le=99)
    revealed_safe: int = Field(default=0, ge=0)


class CrashRequest(BaseModel):
    multiplier: float = Field(ge=1, le=1000)


class ShellRequest(BaseModel):
    cups: int = Field(ge=2, le=10)


@router.get("/status")
async def status(user=Depends(get_current_user)):  # noqa: B008
    async with get_conn() as conn:
        return await _state(conn, user)


@router.post("/subscribe")
async def subscribe(  # noqa: B008
    body: SubscribeRequest,
    user=Depends(get_current_user),  # noqa: B008
):
    async with get_conn() as conn, conn.transaction():
        try:
            return await purchase_subscription(conn, user["id"], body.idempotency_key)
        except ValueError as exc:
            # Ledger отклоняет списание при нехватке монет.
            raise HTTPException(status_code=402, detail="insufficient_balance") from exc


@router.post("/mines")
async def predictor_mines(  # noqa: B008
    body: MinesRequest,
    user=Depends(get_current_user),  # noqa: B008
):
    async with get_conn() as conn:
        await require_subscription(conn, user)
    return await ask("/v1/mines/strategy", body.model_dump())


@router.post("/crash")
async def predictor_crash(  # noqa: B008
    body: CrashRequest,
    user=Depends(get_current_user),  # noqa: B008
):
    async with get_conn() as conn:
        await require_subscription(conn, user)
    return await ask("/v1/crash/survival", body.model_dump())


@router.post("/shell")
async def predictor_shell(  # noqa: B008
    body: ShellRequest,
    user=Depends(get_current_user),  # noqa: B008
):
    async with get_conn() as conn:
        await require_subscription(conn, user)
    return await ask("/v1/shell/probability", body.model_dump())
