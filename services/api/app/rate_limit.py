from fastapi import HTTPException, Request

from app.events import redis_client


async def rate_limit(request: Request, scope: str, max_attempts: int, window_seconds: int, block_seconds: int, subject: str | None = None) -> None:
    base = f"rate_limit:{scope}:{subject or request.client.host}"
    blocked_key = f"{base}:blocked"
    attempts_key = f"{base}:attempts"

    if await redis_client.exists(blocked_key):
        raise HTTPException(status_code=429, detail="Слишком много попыток", headers={"Retry-After": str(block_seconds)})

    attempts = await redis_client.incr(attempts_key)
    if attempts == 1:
        await redis_client.expire(attempts_key, window_seconds)

    if attempts > max_attempts:
        await redis_client.set(blocked_key, 1, ex=block_seconds)
        raise HTTPException(status_code=429, detail="Слишком много попыток", headers={"Retry-After": str(block_seconds)})
