"""
Project PIONEER - Hermes Webhook Security

Validates incoming webhook requests from Hermes using:
- HMAC SHA256 signature (X-Hermes-Signature)
- Timestamp / replay protection with ±90s clock skew
- Cache-backed replay mitigation (5 minute window)
"""
from __future__ import annotations

import hashlib
import hmac
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

logger = logging.getLogger(__name__)


class WebhookSecurityError(Exception):
    """Base error for webhook validation."""


class InvalidSignatureError(WebhookSecurityError):
    """Raised when the signature header is missing or invalid."""


class ReplayDetectedError(WebhookSecurityError):
    """Raised when a payload has already been processed recently."""


class InvalidTimestampError(WebhookSecurityError):
    """Raised when the timestamp is outside acceptable window."""


@dataclass(frozen=True)
class ValidationResult:
    signature: str
    timestamp: datetime


class HermesWebhookSecurity:
    signature_header = "X-Hermes-Signature"
    timestamp_header = "X-Timestamp"
    signature_prefix = "sha256="
    cache_prefix = "pioneer:webhook:signature:"
    replay_window_seconds = 5 * 60
    clock_skew_seconds = 90

    def __init__(self, secret: str | None = None):
        self.secret = secret or getattr(settings, "HERMES_WEBHOOK_SECRET", "")
        if not self.secret:
            raise InvalidSignatureError("Webhook secret not configured")

    def validate(self, body: bytes, headers) -> ValidationResult:
        signature = self._extract_signature(headers)
        expected_signature = self._compute_signature(body)

        if not hmac.compare_digest(signature, expected_signature):
            logger.warning("Webhook signature mismatch (expected %s, got %s)", expected_signature[:10], signature[:10])
            raise InvalidSignatureError("HMAC signature mismatch")

        timestamp = self._extract_timestamp(headers)
        self._guard_replay(signature, timestamp)

        return ValidationResult(signature=signature, timestamp=timestamp)

    def _extract_signature(self, headers) -> str:
        value = headers.get(self.signature_header, "")
        if not value or not value.startswith(self.signature_prefix):
            raise InvalidSignatureError("Signature must use 'sha256=<hex>' format")
        signature = value[len(self.signature_prefix):].strip()
        if len(signature) != 64:
            raise InvalidSignatureError("Signature must be 64 hex characters")
        return signature

    def _compute_signature(self, body: bytes) -> str:
        if body is None:
            body = b""
        digest = hmac.new(self.secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
        return digest

    def _extract_timestamp(self, headers) -> datetime:
        raw = headers.get(self.timestamp_header)
        if raw is None:
            raise InvalidTimestampError("X-Timestamp header missing")

        ts = self._parse_timestamp(raw)
        now = timezone.now()

        min_time = now - timedelta(seconds=self.replay_window_seconds + self.clock_skew_seconds)
        max_time = now + timedelta(seconds=self.clock_skew_seconds)
        if not (min_time <= ts <= max_time):
            raise InvalidTimestampError("Timestamp outside allowed window")

        return ts

    def _guard_replay(self, signature: str, timestamp: datetime) -> None:
        cache_key = f"{self.cache_prefix}{signature}:{int(timestamp.timestamp())}"
        added = cache.add(cache_key, True, timeout=self.replay_window_seconds)
        if not added:
            raise ReplayDetectedError("Replay detected")

    @staticmethod
    def _parse_timestamp(value: str) -> datetime:
        # Accept epoch seconds or ISO8601
        try:
            epoch = float(value)
            return datetime.fromtimestamp(epoch, tz=timezone.utc)
        except (ValueError, TypeError):
            pass

        from dateutil import parser

        dt = parser.isoparse(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        else:
            dt = dt.astimezone(timezone.utc)
        return dt
