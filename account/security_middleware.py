from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

from django.core.cache import cache
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.utils import timezone

from account.models import BlockedIP, UserSession


logger = logging.getLogger(__name__)

BLOCKED_IP_CACHE_TTL = 300
SESSION_TOUCH_THROTTLE = 300
BLOCKED_IP_CACHE_KEY = "account:blocked-ip:{ip_address}"
CACHE_RETRY_INTERVAL = 30
LOCAL_SESSION_TOUCH_LIMIT = 4096

_cache_state_lock = threading.Lock()
_cache_unavailable_until = 0.0
_local_session_touches: OrderedDict[str, float] = OrderedDict()


def _cache_is_temporarily_unavailable() -> bool:
    with _cache_state_lock:
        return time.monotonic() < _cache_unavailable_until


def _mark_cache_unavailable(operation: str) -> None:
    """Avoid retrying a known-down Redis connection on every request."""
    global _cache_unavailable_until
    now = time.monotonic()
    with _cache_state_lock:
        was_already_unavailable = now < _cache_unavailable_until
        _cache_unavailable_until = now + CACHE_RETRY_INTERVAL
    if not was_already_unavailable:
        # These errors are expected during a Redis outage; omit exc_info so a
        # handled connection failure does not flood the development server log.
        logger.warning("Cache unavailable during %s; using the database/local throttle temporarily.", operation)


def _mark_cache_available() -> None:
    global _cache_unavailable_until
    with _cache_state_lock:
        _cache_unavailable_until = 0.0


def _local_session_touch_is_throttled(session_key: str) -> bool:
    now = time.monotonic()
    with _cache_state_lock:
        expired_keys = [key for key, expires_at in _local_session_touches.items() if expires_at <= now]
        for key in expired_keys:
            _local_session_touches.pop(key, None)

        expires_at = _local_session_touches.get(session_key)
        if expires_at is not None and expires_at > now:
            _local_session_touches.move_to_end(session_key)
            return True

        _local_session_touches[session_key] = now + SESSION_TOUCH_THROTTLE
        _local_session_touches.move_to_end(session_key)
        while len(_local_session_touches) > LOCAL_SESSION_TOUCH_LIMIT:
            _local_session_touches.popitem(last=False)
        return False


def client_ip(request) -> str:
    return (request.META.get("REMOTE_ADDR") or "").strip()


def blocked_ip_cache_key(ip_address: str) -> str:
    return BLOCKED_IP_CACHE_KEY.format(ip_address=ip_address)


def invalidate_blocked_ip_cache(ip_address: str | None = None) -> None:
    """Drop cached block state so admin actions take effect immediately."""
    if not ip_address:
        return
    if _cache_is_temporarily_unavailable():
        return
    try:
        cache.delete(blocked_ip_cache_key(ip_address))
    except Exception:
        _mark_cache_unavailable("invalidating blocked-IP state")


class AccountSecurityMiddleware:
    """Reject blocked IPs and keep session activity timestamps fresh."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        ip_address = client_ip(request)
        is_staff = bool(getattr(getattr(request, "user", None), "is_staff", False))
        if ip_address and not is_staff and self._is_blocked(ip_address):
            logger.warning("Blocked IP attempted access: %s %s", ip_address, request.path)
            return HttpResponseForbidden("دسترسی شما به این سایت محدود شده است.")

        response = self.get_response(request)
        self._touch_session(request)
        return response

    def _is_blocked(self, ip_address: str) -> bool:
        cache_key = blocked_ip_cache_key(ip_address)
        cached = None
        if not _cache_is_temporarily_unavailable():
            try:
                cached = cache.get(cache_key)
                _mark_cache_available()
            except Exception:
                # The database remains the source of truth when Redis/cache is down.
                _mark_cache_unavailable("checking blocked-IP state")
        if cached is not None:
            return bool(cached)

        now = timezone.now()
        block = (
            BlockedIP.objects.filter(ip_address=ip_address, is_active=True)
            .filter(Q(expires_at__isnull=True) | Q(expires_at__gt=now))
            .values("expires_at")
            .first()
        )
        blocked = block is not None
        cache_ttl = BLOCKED_IP_CACHE_TTL
        if blocked and block["expires_at"]:
            remaining = int((block["expires_at"] - now).total_seconds())
            cache_ttl = min(cache_ttl, max(1, remaining))
        if not _cache_is_temporarily_unavailable():
            try:
                cache.set(cache_key, blocked, cache_ttl)
                _mark_cache_available()
            except Exception:
                _mark_cache_unavailable("storing blocked-IP state")
        return blocked

    def _touch_session(self, request) -> None:
        user = getattr(request, "user", None)
        if not user or not getattr(user, "is_authenticated", False):
            return
        session_key = getattr(getattr(request, "session", None), "session_key", None)
        if not session_key:
            return

        def update_last_seen() -> None:
            if not _local_session_touch_is_throttled(session_key):
                UserSession.objects.filter(session_key=session_key).update(last_seen_at=timezone.now())

        cache_key = f"account:session-touch:{session_key}"
        if _cache_is_temporarily_unavailable():
            update_last_seen()
            return

        try:
            if cache.get(cache_key):
                return
        except Exception:
            # Keep the panel available; the timestamp update below can proceed
            # without the cache-based write throttle.
            _mark_cache_unavailable("checking session activity throttle")
            update_last_seen()
            return
        else:
            _mark_cache_available()
            try:
                cache.set(cache_key, True, SESSION_TOUCH_THROTTLE)
            except Exception:
                _mark_cache_unavailable("storing session activity throttle")
                update_last_seen()
                return
        UserSession.objects.filter(session_key=session_key).update(last_seen_at=timezone.now())
