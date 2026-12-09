"""Отдельный бот предсказателя: его initData принимается, чужой токен — нет."""

import pytest
from fastapi import HTTPException

from app.api.auth import TelegramAuthRequest, auth_telegram
from app.auth.jwt import verify_claims
from app.config import settings
from tests.test_auth import make_init_data

PREDICTOR_TOKEN = "777777777:AApredictor-token-for-tests-only"
MAIN_TOKEN = "123456789:AAmain-token-for-tests-only"


@pytest.fixture()
def bots(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", MAIN_TOKEN)
    monkeypatch.setattr(settings, "predictor_bot_token", PREDICTOR_TOKEN)


@pytest.mark.asyncio
async def test_predictor_bot_init_data_authenticates(bots):
    body = TelegramAuthRequest(init_data=make_init_data(PREDICTOR_TOKEN), auth_bot_id=777777777)
    result = await auth_telegram(body)
    claims = verify_claims(result["access_token"])
    assert claims.scope == "primary"
    assert claims.auth_bot_id == 777777777
    assert claims.user_id > 0


@pytest.mark.asyncio
async def test_predictor_bot_id_with_wrong_signature_is_rejected(bots):
    # initData подписан основным ботом, но выдан за бота предсказателя.
    body = TelegramAuthRequest(init_data=make_init_data(MAIN_TOKEN), auth_bot_id=777777777)
    with pytest.raises(HTTPException) as error:
        await auth_telegram(body)
    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_predictor_bot_id_unknown_without_token(monkeypatch):
    monkeypatch.setattr(settings, "bot_token", MAIN_TOKEN)
    monkeypatch.setattr(settings, "predictor_bot_token", "")
    body = TelegramAuthRequest(init_data=make_init_data(PREDICTOR_TOKEN), auth_bot_id=777777777)
    with pytest.raises(HTTPException):
        await auth_telegram(body)


@pytest.mark.asyncio
async def test_predictor_jwt_passes_current_user_check(bots):
    from app.api.deps import get_current_user

    body = TelegramAuthRequest(init_data=make_init_data(PREDICTOR_TOKEN), auth_bot_id=777777777)
    jwt = (await auth_telegram(body))["access_token"]
    user = await get_current_user("Bearer " + jwt)
    assert user["telegram_id"] == 42
    assert user["auth_bot_id"] == 777777777


@pytest.mark.asyncio
async def test_untrusted_bot_id_is_rejected_in_current_user(bots):
    from app.api.deps import get_current_user
    from app.auth.jwt import issue_token
    from app.db import get_conn

    async with get_conn() as conn:
        row = await (await conn.execute("SELECT id FROM users WHERE telegram_id = 42")).fetchone()
    token = issue_token(row["id"], scope="primary", auth_bot_id=555555555)
    with pytest.raises(HTTPException) as error:
        await get_current_user("Bearer " + token)
    assert error.value.status_code == 401
