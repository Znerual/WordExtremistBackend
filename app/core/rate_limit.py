# app/core/rate_limit.py
"""
Counts login attempts per client address, in memory: the server runs as one process.

The address is the one uvicorn reports. X-Forwarded-For is only honoured for proxies that uvicorn
trusts (--forwarded-allow-ips or FORWARDED_ALLOW_IPS; by default only 127.0.0.1).
"""
import math
import time
from collections import OrderedDict, deque
from typing import Optional

from fastapi import Request

from app.core.config import settings

MAX_TRACKED_ADDRESSES = 10_000

# (scope, address) -> times of the counted attempts, oldest first
_attempts: "OrderedDict[tuple, deque]" = OrderedDict()


def client_address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def retry_after(scope: str, address: str, limit: int) -> Optional[int]:
    """Seconds until the address may try again, or None if it may try now. A limit of 0 is off."""
    times = _attempts.get((scope, address))
    if limit <= 0 or not times:
        return None
    start = time.monotonic() - settings.LOGIN_LIMIT_WINDOW_SECONDS
    while times and times[0] <= start:
        times.popleft()
    if len(times) < limit:
        return None
    return max(1, math.ceil(times[-limit] - start))


def record(scope: str, address: str):
    key = (scope, address)
    _attempts.setdefault(key, deque()).append(time.monotonic())
    _attempts.move_to_end(key)
    while len(_attempts) > MAX_TRACKED_ADDRESSES:
        _attempts.popitem(last=False)


def reset():
    _attempts.clear()
