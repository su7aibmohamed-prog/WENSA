"""Fixed-window rate limiter backed by Redis, with an in-process fallback."""

import time
from dataclasses import dataclass

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.constants import RATE_LIMITS
from app.core.logging import get_logger

log = get_logger(__name__)


@dataclass
class LimitResult:
    allowed: bool
    remaining: int
    retry_after: int
    count: int = 0


class RateLimiter:
    def __init__(self, redis: Redis | None, prefix: str = "wensa:rl") -> None:
        self.redis = redis
        self.prefix = prefix
        self._memory: dict[str, tuple[int, float]] = {}

    async def hit(self, action: str, subject: int | str, limit: int | None = None, window: int | None = None) -> LimitResult:
        default_limit, default_window = RATE_LIMITS.get(action, (10, 60))
        limit = limit or default_limit
        window = window or default_window
        bucket = int(time.time() // window)
        key = f"{self.prefix}:{action}:{subject}:{bucket}"
        count: int
        if self.redis is not None:
            try:
                async with self.redis.pipeline(transaction=True) as pipe:
                    pipe.incr(key)
                    pipe.expire(key, window + 1)
                    count, _ = await pipe.execute()
            except RedisError:
                log.warning("ratelimit.redis_unavailable", action=action)
                count = self._memory_hit(key, window)
        else:
            count = self._memory_hit(key, window)
        retry = window - int(time.time() % window)
        return LimitResult(count <= limit, max(limit - count, 0), retry, count)

    async def peek(self, action: str, subject: int | str) -> bool:
        """True if the subject still has quota (without consuming it)."""
        limit, window = RATE_LIMITS.get(action, (10, 60))
        key = f"{self.prefix}:{action}:{subject}:{int(time.time() // window)}"
        if self.redis is not None:
            try:
                raw = await self.redis.get(key)
                return int(raw or 0) < limit
            except RedisError:
                pass
        count, _ = self._memory.get(key, (0, 0.0))
        return count < limit

    def _memory_hit(self, key: str, window: int) -> int:
        now = time.time()
        if len(self._memory) > 50_000:
            self._memory = {k: v for k, v in self._memory.items() if v[1] > now}
        count, expires = self._memory.get(key, (0, now + window))
        count += 1
        self._memory[key] = (count, expires)
        return count
