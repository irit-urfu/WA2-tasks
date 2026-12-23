import asyncio
import json
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator

from app.auth import get_current_user
from app.database import get_connection
from app.events import redis_client
from app.outbox import put_event
from app.rate_limit import rate_limit

router = APIRouter()
logger = logging.getLogger("app.comments")


class CommentIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)

    @field_validator("body")
    @classmethod
    def body_must_not_be_blank(cls, value: str):
        value = value.strip()
        if not value:
            raise ValueError("Comment must not be blank")
        return value


def serialize(row):
    return {
        "id": row["id"],
        "ad_id": row["ad_id"],
        "author_id": row["author_id"],
        "author_name": row["author_name"],
        "body": row["body"],
        "created_at": row["created_at"].isoformat(sep=" ", timespec="seconds"),
        "updated_at": row["updated_at"].isoformat(sep=" ", timespec="seconds"),
        "edited_at": row["edited_at"].isoformat(sep=" ", timespec="seconds") if row["edited_at"] else None,
    }


def list_comments(ad_id: int):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute(
                "SELECT id, ad_id, author_id, author_name, body, created_at, updated_at, edited_at "
                "FROM comments WHERE ad_id=%s ORDER BY created_at, id",
                (ad_id,),
            )
            rows = cur.fetchall()
        return {"items": [serialize(row) for row in rows], "count": len(rows)}
    finally:
        db.close()


def create_comment(ad_id: int, user: dict, body: str):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute(
                "INSERT INTO comments (ad_id, author_id, author_name, body, edited_at) VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)",
                (ad_id, user["id"], user["name"], body),
            )
            comment_id = cur.lastrowid
        with db.cursor() as cur:
            cur.execute(
                "SELECT id, ad_id, author_id, author_name, body, created_at, updated_at, edited_at FROM comments WHERE id=%s",
                (comment_id,),
            )
            comment = serialize(cur.fetchone())
        put_event(db, "new_comment", {"comment": comment})
        db.commit()
        return comment
    finally:
        db.close()


def update_comment(comment_id: int, user: dict, body: str):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute("SELECT author_id, ad_id FROM comments WHERE id=%s", (comment_id,))
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Comment not found")
            if existing["author_id"] != user["id"]:
                raise HTTPException(status_code=403, detail="Not your comment")
            cur.execute("UPDATE comments SET body=%s, edited_at=CURRENT_TIMESTAMP WHERE id=%s", (body, comment_id))
        with db.cursor() as cur:
            cur.execute(
                "SELECT id, ad_id, author_id, author_name, body, created_at, updated_at, edited_at FROM comments WHERE id=%s",
                (comment_id,),
            )
            comment = serialize(cur.fetchone())
        put_event(db, "update_comment", {"comment": comment})
        db.commit()
        return comment
    finally:
        db.close()


def delete_comment(comment_id: int, user: dict):
    db = get_connection()
    try:
        with db.cursor() as cur:
            cur.execute("SELECT author_id, ad_id FROM comments WHERE id=%s", (comment_id,))
            existing = cur.fetchone()
            if not existing:
                raise HTTPException(status_code=404, detail="Comment not found")
            if existing["author_id"] != user["id"]:
                raise HTTPException(status_code=403, detail="Not your comment")
            cur.execute("DELETE FROM comments WHERE id=%s", (comment_id,))
        put_event(db, "delete_comment", {"ad_id": existing["ad_id"], "comment_id": comment_id})
        db.commit()
        return {"ad_id": existing["ad_id"], "comment_id": comment_id}
    finally:
        db.close()


async def invalidate_comments_cache(ad_id: int):
    try:
        await redis_client.delete(f"comments:ad:{ad_id}")
    except Exception as exc:
        logger.warning("comments.cache_invalidate_failed ad_id=%d error=%s", ad_id, type(exc).__name__)


@router.get("/ads/{ad_id}/comments")
async def comments_index(ad_id: int, response: Response):
    cache_enabled = os.getenv("COMMENTS_CACHE_ENABLED", "true").lower() in {"1", "true", "yes", "on"}
    key = f"comments:ad:{ad_id}"
    if cache_enabled:
        try:
            cached = await redis_client.get(key)
            if cached:
                response.headers["X-Comments-Cache"] = "hit"
                return json.loads(cached)
        except Exception as exc:
            logger.warning("comments.cache_read_failed ad_id=%d error=%s", ad_id, type(exc).__name__)

    result = await asyncio.to_thread(list_comments, ad_id)
    if cache_enabled:
        try:
            await redis_client.set(key, json.dumps(result, ensure_ascii=False), ex=30)
            response.headers["X-Comments-Cache"] = "miss"
        except Exception as exc:
            logger.warning("comments.cache_write_failed ad_id=%d error=%s", ad_id, type(exc).__name__)
    else:
        response.headers["X-Comments-Cache"] = "disabled"
    return result


@router.post("/ads/{ad_id}/comments", status_code=201)
async def comments_store(ad_id: int, request: Request, data: CommentIn, user=Depends(get_current_user)):
    await rate_limit(request, "comments", 5, 60, 60, str(user["id"]))
    comment = await asyncio.to_thread(create_comment, ad_id, user, data.body.strip())
    await invalidate_comments_cache(ad_id)
    return comment


@router.put("/comments/{comment_id}")
async def comments_update(comment_id: int, data: CommentIn, user=Depends(get_current_user)):
    comment = await asyncio.to_thread(update_comment, comment_id, user, data.body.strip())
    await invalidate_comments_cache(comment["ad_id"])
    return comment


@router.delete("/comments/{comment_id}")
async def comments_destroy(comment_id: int, user=Depends(get_current_user)):
    event = await asyncio.to_thread(delete_comment, comment_id, user)
    await invalidate_comments_cache(event["ad_id"])
    return {"ok": True}
