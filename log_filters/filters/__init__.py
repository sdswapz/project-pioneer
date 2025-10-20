"""
Sensitive logging filters for Project PIONEER.
"""
from __future__ import annotations

import logging
import re
from typing import Iterable, Tuple


class SensitiveDataFilter(logging.Filter):
    """
    Redacts secret tokens, credentials, and other sensitive payloads from logs.
    Ensures SOC 2 control requirements for log hygiene.
    """

    _REPLACEMENTS: Tuple[Tuple[re.Pattern, str], ...] = (
        (re.compile(r"Bearer\s+[A-Za-z0-9\.\-_]+", re.IGNORECASE), "Bearer [REDACTED]"),
        (re.compile(r'"password"\s*:\s*"[^"]*"', re.IGNORECASE), '"password": "[REDACTED]"'),
        (re.compile(r'"secret"\s*:\s*"[^"]*"', re.IGNORECASE), '"secret": "[REDACTED]"'),
        (re.compile(r"AKIA[0-9A-Z]{16}"), "[REDACTED:AWS_ACCESS_KEY]"),
        (re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])"), "[REDACTED:SECRET]"),
        (re.compile(r"gh[pous]_?[0-9A-Za-z]{36}"), "[REDACTED:GITHUB_TOKEN]"),
        (re.compile(r"https://hooks\.slack\.com/services/[A-Z0-9/]+", re.IGNORECASE), "[REDACTED:SLACK_WEBHOOK]"),
        (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED:SSN]"),
        (re.compile(r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b"), "[REDACTED:CARD]"),
        (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED:EMAIL]"),
    )

    def filter(self, record: logging.LogRecord) -> bool:
        message = self._safe_get_message(record)
        sanitized = self._apply_replacements(message, self._REPLACEMENTS)
        record.msg = sanitized
        record.args = ()

        if hasattr(record, "request_body"):
            record.request_body = "[REDACTED]"
        if hasattr(record, "body"):
            record.body = "[REDACTED]"
        return True

    @staticmethod
    def _safe_get_message(record: logging.LogRecord) -> str:
        try:
            return record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return str(record.msg)

    @staticmethod
    def _apply_replacements(message: str, replacements: Iterable[Tuple[re.Pattern, str]]) -> str:
        sanitized = message
        for pattern, replacement in replacements:
            sanitized = pattern.sub(replacement, sanitized)
        return sanitized


__all__ = ["SensitiveDataFilter"]
