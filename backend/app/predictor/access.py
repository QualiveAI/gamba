"""Подписка на Predictor: проверка срока, покупка за монеты через ledger."""

from app.config import settings
from core.engine.ledger.ledger import post_entry


async def subscription_state(conn, user_id: int) -> dict:
    """Активная подписка и условия покупки; подписки стекаются по времени."""
    row = await (
        await conn.execute(
            "SELECT max(ends_at) AS ends_at FROM user_subscriptions "
            "WHERE user_id = %s AND active = TRUE AND ends_at > now()",
            (user_id,),
        )
    ).fetchone()
    ends = row["ends_at"] if row else None
    return {
        "active": ends is not None,
        "ends_at": ends.isoformat() if ends else None,
        "price_units": settings.predictor_sub_price_units,
        "days": settings.predictor_sub_days,
    }


async def purchase_subscription(conn, user_id: int, idempotency_key: str) -> dict:
    """Списать цену подписки и продлить срок. Повтор ключа не списывает второй раз."""
    price = settings.predictor_sub_price_units
    days = settings.predictor_sub_days
    ref = f"predictor-sub:{idempotency_key}"
    duplicate = await (
        await conn.execute(
            "SELECT 1 FROM ledger_entries "
            "WHERE user_id = %s AND currency = 'units' AND ref_id = %s",
            (user_id, ref),
        )
    ).fetchone()
    if not duplicate:
        await post_entry(conn, user_id, "units", -price, "predictor_subscription", ref)
        # Новая подписка начинается не раньше текущей активной: продлеваем её.
        await conn.execute(
            "INSERT INTO user_subscriptions (user_id, ends_at, active) "
            "VALUES (%s, GREATEST(now(), coalesce((SELECT max(ends_at) FROM user_subscriptions "
            "WHERE user_id = %s AND active AND ends_at > now()), now())) "
            "+ make_interval(days => %s), TRUE)",
            (user_id, user_id, days),
        )
    return (await subscription_state(conn, user_id)) | {
        "charged": not duplicate,
        "charged_units": 0 if duplicate else price,
    }
