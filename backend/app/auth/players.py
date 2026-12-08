"""Токен страницы игроков: пароль вместо Telegram, доступ только на чтение /admin/users*.

Токен подписан тем же jwt_secret, но это не пользовательский JWT: отдельный
формат `payload.signature`, claim `kind: players` и короткий срок. verify_claims
его не примет, а require_admin не видит смысла его проверять сам.
"""

import base64
import hashlib
import hmac
import json
import time

from app.config import settings

KIND = "players"
TTL_SECONDS = 12 * 3600
_MAX_TOKEN = 2048


class PlayersTokenError(Exception):
    pass


def configured() -> bool:
    return len(settings.admin_players_password) >= 8


def password_matches(value: str) -> bool:
    expected = settings.admin_players_password
    if not configured() or not isinstance(value, str) or len(value) > 256:
        return False
    return hmac.compare_digest(value.encode(), expected.encode())


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)


def _sign(payload: bytes) -> bytes:
    return hmac.new(settings.jwt_secret.encode(), b"players." + payload, hashlib.sha256).digest()


def issue() -> str:
    now = int(time.time())
    payload = json.dumps(
        {"kind": KIND, "iat": now, "exp": now + TTL_SECONDS}, separators=(",", ":")
    )
    raw = payload.encode()
    return f"{_b64(raw)}.{_b64(_sign(raw))}"


def verify(token: str) -> bool:
    if not isinstance(token, str) or not token or len(token) > _MAX_TOKEN:
        return False
    try:
        raw_b64, sig_b64 = token.split(".")
        raw = _unb64(raw_b64)
        if not hmac.compare_digest(_unb64(sig_b64), _sign(raw)):
            return False
        payload = json.loads(raw)
        now = int(time.time())
        return (
            payload.get("kind") == KIND
            and type(payload.get("iat")) is int
            and type(payload.get("exp")) is int
            and payload["iat"] <= now + 30
            and payload["exp"] > now
            and payload["exp"] <= payload["iat"] + TTL_SECONDS
        )
    except (ValueError, TypeError, UnicodeError, json.JSONDecodeError):
        return False
