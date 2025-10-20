"""
Extended health check helpers for Project PIONEER.

Encapsulates the necessary checks for readiness/liveness endpoints and makes
it easier to unit test behaviour.
"""
from __future__ import annotations

import socket
from dataclasses import dataclass
from typing import Callable, Dict

from django.conf import settings
from django.core.cache import cache
from django.db import connection

from ingestion.webhook_security import HermesWebhookSecurity


@dataclass
class HealthStatus:
    name: str
    healthy: bool
    detail: str = ""


def check_database() -> HealthStatus:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return HealthStatus("database", True)
    except Exception as exc:
        return HealthStatus("database", False, detail=str(exc))


def check_cache() -> HealthStatus:
    try:
        cache_key = "pioneer:health:ping"
        cache.set(cache_key, "pong", timeout=5)
        success = cache.get(cache_key) == "pong"
        return HealthStatus("cache", bool(success), detail="" if success else "cache mismatch")
    except Exception as exc:
        return HealthStatus("cache", False, detail=str(exc))


def check_jwks() -> HealthStatus:
    try:
        HermesWebhookSecurity()  # Ensures secret configured
        return HealthStatus("jwks", True)
    except Exception as exc:
        return HealthStatus("jwks", False, detail=str(exc))


def check_magellan_connectivity() -> HealthStatus:
    try:
        url = getattr(settings, "MAGELLAN_API_URL", "")
        hostname = url.split("//")[-1].split(":")[0] if url else ""
        if not hostname:
            raise ValueError("MAGELLAN_API_URL not configured")
        socket.gethostbyname(hostname)
        return HealthStatus("magellan_dns", True)
    except Exception as exc:
        return HealthStatus("magellan_dns", False, detail=str(exc))


def readiness_report(include_network: bool = False) -> Dict[str, Dict[str, str]]:
    checks = [check_database, check_cache, check_jwks]
    if include_network:
        checks.append(check_magellan_connectivity)

    results = {check.__name__.replace("check_", ""): check() for check in checks}
    payload = {name: {"healthy": status.healthy, "detail": status.detail} for name, status in results.items()}
    payload["overall"] = "ready" if all(status.healthy for status in results.values()) else "degraded"
    return payload
