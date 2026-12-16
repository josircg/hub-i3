"""Per-IP limit on completed sign-ups, shared by the web form and the API (``POST /api/auth/users/``).

Only sign-ups that were actually created are counted; invalid or duplicate attempts create nothing (no account, no
e-mail), so they do not use up the quota. The counter is a sliding window kept in the default Django cache as a list
of timestamps: ``cache.incr`` is not used because it resets the entry timeout to the cache default.

The check and the count are separate steps without a lock, so concurrent requests from the same IP may exceed the
limit by a few sign-ups.
"""
import hashlib
import math
import time

from django.conf import settings
from django.core.cache import cache


def get_client_ip(request):
    """Client IP: first ``X-Forwarded-For`` entry (set by nginx, see docs/nginx.conf) or ``REMOTE_ADDR``."""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip


def _cache_key(request):
    ip = get_client_ip(request) or 'unknown'
    return 'signup_rate_' + hashlib.sha256(ip.strip().encode()).hexdigest()


def _recent(request, now):
    window = settings.SIGNUP_RATE_LIMIT_WINDOW
    return [t for t in cache.get(_cache_key(request), []) if t > now - window]


def signup_retry_after(request):
    """Seconds until the client may sign up again, or ``0`` when it is under the limit (or the limit is off)."""
    limit = settings.SIGNUP_RATE_LIMIT_MAX
    if limit <= 0:
        return 0
    now = time.time()
    recent = _recent(request, now)
    if len(recent) < limit:
        return 0
    # The oldest sign-up still inside the window that must expire to free a slot
    oldest = sorted(recent)[len(recent) - limit]
    return max(1, math.ceil(oldest + settings.SIGNUP_RATE_LIMIT_WINDOW - now))


def register_signup(request):
    """Count one completed sign-up for the client IP."""
    if settings.SIGNUP_RATE_LIMIT_MAX <= 0:
        return
    now = time.time()
    recent = _recent(request, now)
    recent.append(now)
    cache.set(_cache_key(request), recent, timeout=settings.SIGNUP_RATE_LIMIT_WINDOW)
