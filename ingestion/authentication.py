"""
Project PIONEER - Aegis JWT Authentication

Implements JWKS-backed RS256 JWT validation with a 5 minute cache window.
Produces a lightweight user object embedding the claims we care about for
authorization checks (features, permissions, roles, tenant scoping, etc.).

Reference: docs/IMPLEMENTATION_GUIDE.md Sections 4 & 15.
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Optional, Tuple

import jwt
from django.conf import settings
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

logger = logging.getLogger(__name__)


class _JWKSClientCache:
    """Thread-safe helper that caches the PyJWKClient instance for TTL seconds."""

    _lock = threading.Lock()
    _client: Optional[jwt.PyJWKClient] = None
    _expires_at: float = 0.0
    ttl_seconds: int = 300  # 5 minutes

    @classmethod
    def get_client(cls) -> jwt.PyJWKClient:
        now = time.time()
        if cls._client and now < cls._expires_at:
            return cls._client

        with cls._lock:
            if cls._client and now < cls._expires_at:
                return cls._client

            jwks_url = getattr(settings, "AEGIS_JWKS_URL", "")
            if not jwks_url:
                raise AuthenticationFailed("JWKS URL is not configured")

            logger.debug("Refreshing JWKS client from %s", jwks_url)
            cls._client = jwt.PyJWKClient(jwks_url, cache_keys=True)
            cls._expires_at = now + cls.ttl_seconds
            return cls._client


@dataclass
class AegisUser:
    """Minimal user object backed by JWT claims."""

    id: str
    tenant_id: str
    workspace_id: Optional[str]
    project_ids: list
    email: Optional[str]
    roles: list
    features: list
    permissions: dict

    is_authenticated: bool = True

    def has_feature(self, feature: str) -> bool:
        return feature in (self.features or [])

    def has_permission_scope(self, scope: str) -> bool:
        if not self.permissions:
            return False
        for scopes in self.permissions.values():
            if scope in scopes:
                return True
        return False

    def __str__(self) -> str:  # pragma: no cover - string repr not critical
        return f"AegisUser({self.email or self.id})"


class AegisJWTAuthentication(BaseAuthentication):
    """
    DRF authentication class that validates RS256 JWTs issued by Project Aegis.

    The JWT must include:
    - tenant_id (UUID string)
    - sub (user id)
    Optional:
    - workspace_id
    - project_ids
    - email
    - roles, features, permissions
    """

    keyword = "Bearer"

    def authenticate(self, request) -> Optional[Tuple[AegisUser, str]]:
        auth = get_authorization_header(request).decode("utf-8")
        if not auth or not auth.startswith(f"{self.keyword} "):
            return None

        token = auth[len(self.keyword) + 1 :].strip()
        if not token:
            raise AuthenticationFailed("Authorization header missing token")

        payload = self._decode_jwt(token)
        user = self._build_user_from_claims(payload)

        logger.debug(
            "JWT auth successful for user=%s tenant=%s",
            user.id,
            user.tenant_id,
            extra={"tenant_id": user.tenant_id, "user_id": user.id},
        )

        return user, token

    def _decode_jwt(self, token: str) -> dict:
        try:
            client = _JWKSClientCache.get_client()
            signing_key = client.get_signing_key_from_jwt(token).key
            audience = getattr(settings, "AEGIS_JWT_AUDIENCE", None)

            options = {"verify_aud": bool(audience)}
            payload = jwt.decode(
                token,
                signing_key,
                algorithms=["RS256"],
                audience=audience,
                issuer=getattr(settings, "AEGIS_API_URL", None),
                options=options,
            )
            return payload

        except jwt.ExpiredSignatureError as exc:
            logger.warning("JWT expired: %s", exc)
            raise AuthenticationFailed("Token has expired") from exc
        except jwt.InvalidAudienceError as exc:
            logger.warning("JWT invalid audience: %s", exc)
            raise AuthenticationFailed("Invalid token audience") from exc
        except jwt.InvalidIssuerError as exc:
            logger.warning("JWT invalid issuer: %s", exc)
            raise AuthenticationFailed("Invalid token issuer") from exc
        except (jwt.PyJWKClientError, jwt.DecodeError, jwt.InvalidTokenError) as exc:
            logger.warning("JWT validation error: %s", exc)
            raise AuthenticationFailed("Invalid authentication token") from exc
        except Exception as exc:  # pragma: no cover - defensive catch
            logger.error("JWT authentication unexpected error: %s", exc, exc_info=True)
            raise AuthenticationFailed("Authentication service unavailable") from exc

    @staticmethod
    def _build_user_from_claims(payload: dict) -> AegisUser:
        tenant_id = payload.get("tenant_id")
        if not tenant_id:
            raise AuthenticationFailed("tenant_id claim missing in token")

        user_id = payload.get("sub")
        if not user_id:
            raise AuthenticationFailed("sub claim missing in token")

        return AegisUser(
            id=str(user_id),
            tenant_id=str(tenant_id),
            workspace_id=payload.get("workspace_id"),
            project_ids=payload.get("project_ids", []) or [],
            email=payload.get("email"),
            roles=payload.get("roles", []) or [],
            features=payload.get("features", []) or [],
            permissions=payload.get("permissions", {}) or {},
        )
