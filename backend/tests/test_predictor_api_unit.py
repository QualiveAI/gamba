"""Predictor API: подписка обязательна, воркер не вызывается без неё."""

import httpx
import pytest
from fastapi import FastAPI

from app.api import predictor
from app.api.deps import get_current_user


@pytest.fixture(autouse=True)
def reset_transport():
    yield
    predictor.configure_predictor_transport(None)


def make_app(monkeypatch, active: bool, transport=None) -> FastAPI:
    app = FastAPI()
    app.include_router(predictor.router)
    app.dependency_overrides[get_current_user] = lambda: {"id": 7}

    async def state(conn, user_id):
        return {"active": active, "ends_at": None, "price_units": 500, "days": 30}

    monkeypatch.setattr(predictor, "subscription_state", state)
    predictor.configure_predictor_transport(transport)
    return app


async def call(app, method: str, path: str, **kwargs):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


@pytest.mark.asyncio
async def test_without_subscription_worker_is_not_called(monkeypatch):
    seen = []
    transport = httpx.MockTransport(
        lambda request: seen.append(request.url) or httpx.Response(200, json={})
    )
    app = make_app(monkeypatch, active=False, transport=transport)
    for path, body in (
        ("/predictor/shell", {"cups": 4}),
        ("/predictor/mines", {"mine_count": 3}),
        ("/predictor/crash", {"multiplier": 2}),
    ):
        res = await call(app, "POST", path, json=body)
        assert res.status_code == 403
        assert res.json()["detail"] == "predictor_subscription_required"
    assert seen == []


@pytest.mark.asyncio
async def test_subscriber_gets_worker_result(monkeypatch):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.read().decode()))
        return httpx.Response(200, json={"probability": 0.25, "warning": "random"})

    app = make_app(monkeypatch, active=True, transport=httpx.MockTransport(handler))
    res = await call(app, "POST", "/predictor/shell", json={"cups": 4})
    assert res.status_code == 200
    assert res.json()["probability"] == 0.25
    assert seen == [("/v1/shell/probability", '{"cups":4}')]


@pytest.mark.asyncio
async def test_worker_down_and_bad_response(monkeypatch):
    def down(request):
        raise httpx.ConnectError("no worker", request=request)

    app = make_app(monkeypatch, active=True, transport=httpx.MockTransport(down))
    assert (await call(app, "POST", "/predictor/crash", json={"multiplier": 2})).status_code == 503

    bad = httpx.MockTransport(
        lambda request: httpx.Response(400, json={"error": "invalid_request"})
    )
    app = make_app(monkeypatch, active=True, transport=bad)
    assert (await call(app, "POST", "/predictor/crash", json={"multiplier": 2})).status_code == 502


@pytest.mark.asyncio
async def test_status_and_input_validation(monkeypatch):
    app = make_app(monkeypatch, active=False)
    status = (await call(app, "GET", "/predictor/status")).json()
    assert status == {"active": False, "ends_at": None, "price_units": 500, "days": 30}
    assert (await call(app, "POST", "/predictor/shell", json={"cups": 1})).status_code == 422
    assert (await call(app, "POST", "/predictor/mines", json={"mine_count": 0})).status_code == 422
