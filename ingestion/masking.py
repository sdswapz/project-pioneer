"""
Automated evidence masking utilities.

Provides SnippetMasker to detect and redact sensitive secrets / PII before
storing or returning snippets to clients. Implements the permission tiers
described in docs/IMPLEMENTATION_GUIDE.md Section 5.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Iterable, Optional


class SnippetMasker:
    """
    Apply masking rules to code snippets or evidence blobs.

    Access Levels:
        1. Default → return opaque snippet_ref only
        2. snippet:read scope → return fully masked snippet
        3. snippet:read + security_admin + explicit expose_raw → minimally masked
    """

    SECRET_PATTERNS = {
        "aws_access_key": r"AKIA[0-9A-Z]{16}",
        "aws_secret_key": r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+=]{40}(?![A-Za-z0-9/+=])",
        "gcp_api_key": r"AIza[0-9A-Za-z\-_]{35}",
        "github_token": r"gh[pous]_?[0-9A-Za-z]{36}",
        "slack_webhook": r"https://hooks\.slack\.com/services/[A-Z0-9]{9}/[A-Z0-9]{9,}/[A-Za-z0-9]{24}",
        "generic_api_key": r"(api[_-]?key|token)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9\-_]{20,}",
        "password": r"(password|passwd|pwd)[\"']?\s*[:=]\s*[\"']?[^\"'\s]+",
        "email": r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        "ssn": r"\b\d{3}-\d{2}-\d{4}\b",
        "credit_card": r"\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b",
    }

    REDACTION_TEMPLATE = "[REDACTED:{label}]"

    @classmethod
    def mask(
        cls,
        snippet: str,
        *,
        allow_debug: bool = False,
        user_roles: Optional[Iterable[str]] = None,
        permission_scopes: Optional[Iterable[str]] = None,
        expose_raw: bool = False,
    ) -> "MaskedSnippet":
        """
        Return a MaskedSnippet describing how the snippet should be stored/responded.
        """
        roles = {role.lower() for role in (user_roles or [])}
        scopes = {scope for scope in (permission_scopes or [])}

        if not snippet:
            return MaskedSnippet(snippet_ref=None, masked_snippet=None, exposed=False)

        if not allow_debug or "snippet:read" not in scopes:
            # No permission to receive snippet content.
            return MaskedSnippet(snippet_ref=cls._hash_snippet(snippet), masked_snippet=None, exposed=False)

        # Apply redaction rules
        masked = cls._apply_redactions(snippet)

        if expose_raw and "security_admin" in roles:
            # Provide masked snippet but mark as exposed (minimal masking still applied)
            return MaskedSnippet(snippet_ref=None, masked_snippet=masked, exposed=True)

        return MaskedSnippet(snippet_ref=None, masked_snippet=masked, exposed=False)

    @classmethod
    def _apply_redactions(cls, snippet: str) -> str:
        masked = snippet
        for label, pattern in cls.SECRET_PATTERNS.items():
            masked = re.sub(pattern, cls.REDACTION_TEMPLATE.format(label=label.upper()), masked, flags=re.IGNORECASE)
        return masked

    @staticmethod
    def _hash_snippet(snippet: str) -> str:
        digest = hashlib.sha256(snippet.encode("utf-8")).hexdigest()[:32]
        return f"snippet://{digest}"


@dataclass
class MaskedSnippet:
    """Return structure for SnippetMasker.mask()"""

    snippet_ref: Optional[str]
    masked_snippet: Optional[str]
    exposed: bool

    def to_dict(self) -> dict:
        payload = {
            "masked": self.masked_snippet is not None,
            "exposed": self.exposed,
        }
        if self.snippet_ref:
            payload["snippet_ref"] = self.snippet_ref
        if self.masked_snippet is not None:
            payload["snippet"] = self.masked_snippet
        return payload
