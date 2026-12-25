import hashlib
import json
import logging
import os
from functools import lru_cache

import redis

log = logging.getLogger("cache")

CACHE_TTL_SECONDS = 3600  # cavab 1 saat saxlanır
VERSION_KEY = "data_version"


@lru_cache
def get_redis() -> redis.Redis:
    url = os.environ.get("REDIS_URL", "redis://redis:6379/0")
    return redis.Redis.from_url(url, decode_responses=True, socket_timeout=2)


def _key(user_id: int, question: str) -> str:
    """Sualı normallaşdırır (kiçik hərf, artıq boşluqsuz) və verilənlər versiyasını açara qatır.

    user_id açardadır: eyni sualı verən iki nəfər bir-birinin cavabını almasın.
    """
    normalized = " ".join(question.lower().split())
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:32]
    version = get_redis().get(VERSION_KEY) or "0"
    return f"chat:u{user_id}:v{version}:{digest}"


def cache_get(user_id: int, question: str) -> dict | None:
    try:
        value = get_redis().get(_key(user_id, question))
        return json.loads(value) if value else None
    except redis.RedisError as e:
        log.warning("Redis oxuma xətası: %s", e)  # Redis işləməsə də proqram davam edir
        return None


def cache_set(user_id: int, question: str, response: dict) -> None:
    try:
        get_redis().set(_key(user_id, question), json.dumps(response, ensure_ascii=False), ex=CACHE_TTL_SECONDS)
    except redis.RedisError as e:
        log.warning("Redis yazma xətası: %s", e)


def bump_version() -> None:
    """Məlumat dəyişəndə (yeni vakansiya, CV, bal) köhnə cavablar avtomatik etibarsız olur."""
    try:
        get_redis().incr(VERSION_KEY)
    except redis.RedisError as e:
        log.warning("Redis xətası: %s", e)
