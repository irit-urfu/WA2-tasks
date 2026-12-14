import logging
import os

import redis.asyncio as redis

from app.database import get_connection

logger = logging.getLogger(__name__)
redis_client = redis.from_url(
    f"redis://{os.getenv('REDIS_HOST', 'redis')}:{os.getenv('REDIS_PORT', '6379')}",
    decode_responses=True,
)


def update_author_names(user_id: int, new_name: str):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute("UPDATE comments SET author_name=%s WHERE author_id=%s", (new_name, user_id))
        db.commit()
    finally:
        db.close()


async def invalidate_comment_caches():
    try:
        keys = [key async for key in redis_client.scan_iter("comments:ad:*")]
        if keys:
            await redis_client.delete(*keys)
    except Exception as exc:
        logger.warning("comments.cache_invalidate_all_failed error=%s", type(exc).__name__)
