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
