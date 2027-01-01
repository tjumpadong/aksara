"""Authentication seam and Entra-compatible bearer JWT verification."""

from __future__ import annotations

import asyncio
import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import jwt
from fastapi import HTTPException, Request
from jwt import PyJWK, PyJWTError
from jwt.exceptions import (
    ExpiredSignatureError,
    ImmatureSignatureError,
    InvalidAudienceError,
    InvalidIssuerError,
    InvalidSignatureError,
    InvalidTokenError,
    MissingRequiredClaimError,
)
from opentelemetry import trace
from pydantic import ValidationError
from starlette.responses import Response

from aksara.api.exception_handlers import render_http_exception
from aksara.config import ConfigurationError, Settings
from aksara.domain.models import UserContext

_AUDIT_LOGGER = logging.getLogger("aksara.audit")
_TRACER = trace.get_tracer("aksara.api")
_MAX_TOKEN_LENGTH = 16_384
_MAX_JWKS_BYTES = 1_048_576
_DEFAULT_FETCH_TIMEOUT_SECONDS = 5.0
_ALLOWED_ALGORITHMS = ("RS256",)
_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
_MAX_CLAIM_VALUE_LENGTH = 200
_MAX_CLAIMS_VALUES = 1000


class AuthenticationError(Exception):
    """Raised when a bearer token is missing, malformed, invalid, or expired."""

    def __init__(
        self,
        message: str = "Authentication failed.",
        *,
        reason_code: str = "invalid_token",
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code


class AuthorizationError(Exception):
    """Raised when an authenticated caller lacks permission for the operation."""

    def __init__(
        self,
        message: str = "Access denied.",
        *,
        reason_code: str = "forbidden",
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code


UserContextResolver = Callable[[str], Awaitable[UserContext]]
JsonFetcher = Callable[[str], Awaitable[Mapping[str, Any]]]


@dataclass(frozen=True, slots=True)
class AuthConfig:
    """Validated authentication configuration derived from settings."""

    issuer: str
    audience: str
    jwks_cache_seconds: int = 300
    principal_claim: str = "sub"
    roles_claim: str = "roles"
    groups_claim: str = "groups"
    department_claim: str = "department"


@dataclass(frozen=True, slots=True)
class _SigningKey:
    kid: str | None
    key: Any


def require_auth_issuer(settings: Settings) -> str:
    """Return the configured token issuer or raise naming AUTH_ISSUER."""
    if settings.auth_issuer is None:
        raise ConfigurationError("AUTH_ISSUER")
    value = str(settings.auth_issuer).strip().rstrip("/")
    if not value:
        raise ConfigurationError("AUTH_ISSUER")
    return value


def require_auth_audience(settings: Settings) -> str:
    """Return the configured token audience or raise naming AUTH_AUDIENCE."""
    value = "" if settings.auth_audience is None else settings.auth_audience.strip()
    if not value:
        raise ConfigurationError("AUTH_AUDIENCE")
    return value


def build_auth_config(settings: Settings) -> AuthConfig:
    """Build authentication configuration, failing closed on missing identity settings."""
    return AuthConfig(
        issuer=require_auth_issuer(settings),
        audience=require_auth_audience(settings),
        jwks_cache_seconds=min(settings.auth_jwks_cache_seconds, 300),
        principal_claim=settings.auth_principal_claim,
        roles_claim=settings.auth_roles_claim,
        groups_claim=settings.auth_groups_claim,
        department_claim=settings.auth_department_claim,
    )


def build_user_context_resolver(
    settings: Settings,
    *,
    http_fetcher: JsonFetcher | None = None,
    clock: Callable[[], float] | None = None,
    jwks_url: str | None = None,
) -> UserContextResolver | None:
    """Build the production JWT resolver, or None when auth is not configured.

    Authentication is optional only at application construction time so that
    health checks and tests can start without identity configuration; every
    protected endpoint still fails closed with 503 when no resolver exists.
    """
    if settings.auth_issuer is None and settings.auth_audience is None:
        return None
    return JwtUserContextResolver.from_settings(
        settings,
        http_fetcher=http_fetcher,
        clock=clock,
        jwks_url=jwks_url,
    )


async def authenticate_request(request: Request) -> UserContext:
    """Authenticate one request from its bearer token and return trusted context."""
    try:
        token = _extract_bearer_token(request.headers.get("Authorization"))
    except AuthenticationError as error:
        _audit_authentication_failure(error.reason_code)
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    resolver: UserContextResolver | None = getattr(
        request.app.state,
        "user_context_resolver",
        None,
    )
    if resolver is None:
        raise HTTPException(
            status_code=503,
            detail="Authentication service is unavailable.",
        )
    try:
        user_context = await resolver(token)
    except AuthenticationError as error:
        _audit_authentication_failure(error.reason_code)
        raise HTTPException(
            status_code=401,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from None
    except AuthorizationError as error:
        _AUDIT_LOGGER.warning(
            "audit.authorization_denied",
            extra={
                "event": "audit.authorization_denied",
                "outcome": "deny",
                "action": "authenticate",
                "reason_code": error.reason_code,
            },
        )
        raise HTTPException(status_code=403, detail="Access denied.") from None
    _AUDIT_LOGGER.info(
        "audit.authentication_succeeded",
        extra={
            "event": "audit.authentication_succeeded",
            "outcome": "allow",
            "action": "authenticate",
            "principal_id": user_context.principal_id,
        },
    )
    return user_context


def resolved_user_context(request: Request) -> UserContext:
    """Return the identity resolved by the authentication middleware."""
    user_context = getattr(request.state, "user_context", None)
    if not isinstance(user_context, UserContext):
        raise HTTPException(
            status_code=503,
            detail="Authentication service is unavailable.",
        )
    return user_context


def _is_protected_path(path: str) -> bool:
    return path == "/ready" or path.startswith("/api/v1/")


async def authenticate_protected_request(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Authenticate protected routes before FastAPI validates request input."""
    if not _is_protected_path(request.url.path):
        return await call_next(request)
    with _TRACER.start_as_current_span(
        "auth.resolve", record_exception=False, set_status_on_exception=False
    ) as span:
        try:
            user_context = await authenticate_request(request)
        except HTTPException as exc:
            outcome = {
                401: "unauthenticated",
                403: "forbidden",
                503: "unavailable",
            }.get(exc.status_code, "error")
            span.set_attribute("auth.outcome", outcome)
            return await render_http_exception(request, exc)
        span.set_attribute("auth.outcome", "authorized")
    request.state.user_context = user_context
    return await call_next(request)


def _extract_bearer_token(authorization: str | None) -> str:
    if authorization is None or not authorization.strip():
        raise AuthenticationError("Authentication header is missing.", reason_code="missing_token")
    parts = authorization.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise AuthenticationError(
            "Authentication header is invalid.", reason_code="malformed_token"
        )
    token = parts[1].strip()
    if not token or len(token) > _MAX_TOKEN_LENGTH or any(char.isspace() for char in token):
        raise AuthenticationError("Bearer token is malformed.", reason_code="malformed_token")
    return token


def _audit_authentication_failure(reason_code: str) -> None:
    _AUDIT_LOGGER.warning(
        "audit.authentication_failed",
        extra={
            "event": "audit.authentication_failed",
            "outcome": "deny",
            "action": "authenticate",
            "reason_code": reason_code,
        },
    )


class JwtUserContextResolver:
    """Validate RS256 bearer JWTs against a cached JWKS and map trusted claims."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        principal_claim: str = "sub",
        roles_claim: str = "roles",
        groups_claim: str = "groups",
        department_claim: str = "department",
        jwks_cache_seconds: int = 300,
        jwks_url: str | None = None,
        http_fetcher: JsonFetcher | None = None,
        clock: Callable[[], float] | None = None,
        fetch_timeout_seconds: float = _DEFAULT_FETCH_TIMEOUT_SECONDS,
    ) -> None:
        normalized_issuer = issuer.strip().rstrip("/")
        normalized_audience = audience.strip()
        if not normalized_issuer:
            raise ValueError("issuer must be non-empty")
        if not normalized_audience:
            raise ValueError("audience must be non-empty")
        if not 1 <= jwks_cache_seconds <= 300:
            raise ValueError("jwks_cache_seconds must be between 1 and 300")
        for claim_name in (principal_claim, roles_claim, groups_claim, department_claim):
            if not claim_name.strip():
                raise ValueError("claim names must be non-empty")
        if fetch_timeout_seconds <= 0:
            raise ValueError("fetch_timeout_seconds must be positive")
        if jwks_url is not None:
            _validate_remote_url(jwks_url)

        self._issuer = normalized_issuer
        self._audience = normalized_audience
        self._principal_claim = principal_claim
        self._roles_claim = roles_claim
        self._groups_claim = groups_claim
        self._department_claim = department_claim
        self._jwks_cache_seconds = jwks_cache_seconds
        self._jwks_url = jwks_url
        self._http_fetcher = http_fetcher
        self._clock = clock or time.monotonic
        self._fetch_timeout_seconds = fetch_timeout_seconds
        self._keys: tuple[_SigningKey, ...] | None = None
        self._expires_at = 0.0
        self._last_forced_refresh = float("-inf")
        self._lock = asyncio.Lock()

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        http_fetcher: JsonFetcher | None = None,
        clock: Callable[[], float] | None = None,
        jwks_url: str | None = None,
    ) -> JwtUserContextResolver:
        """Build a resolver from application settings."""
        config = build_auth_config(settings)
        return cls(
            issuer=config.issuer,
            audience=config.audience,
            principal_claim=config.principal_claim,
            roles_claim=config.roles_claim,
            groups_claim=config.groups_claim,
            department_claim=config.department_claim,
            jwks_cache_seconds=config.jwks_cache_seconds,
            jwks_url=jwks_url,
            http_fetcher=http_fetcher,
            clock=clock,
        )

    async def __call__(self, token: str) -> UserContext:
        """Resolve a bearer token into a trusted UserContext."""
        claims = await self._decode(token)
        self._reject_incomplete_identity_claims(claims)
        return self._map_claims(claims)

    async def _decode(self, token: str) -> Mapping[str, Any]:
        if not token or len(token) > _MAX_TOKEN_LENGTH or any(char.isspace() for char in token):
            raise AuthenticationError(
                "Bearer token is malformed.",
                reason_code="malformed_token",
            )

        try:
            header = jwt.get_unverified_header(token)
        except PyJWTError as error:
            raise AuthenticationError(
                "Bearer token is malformed.",
                reason_code="malformed_token",
            ) from error
        if not isinstance(header, Mapping):
            raise AuthenticationError(
                "Bearer token is malformed.",
                reason_code="malformed_token",
            )

        algorithm = header.get("alg")
        if not isinstance(algorithm, str) or algorithm not in _ALLOWED_ALGORITHMS:
            raise AuthenticationError(
                "Bearer token algorithm is not accepted.",
                reason_code="unsupported_algorithm",
            )
        kid_value = header.get("kid")
        if kid_value is not None and not isinstance(kid_value, str):
            raise AuthenticationError(
                "Bearer token key identifier is invalid.",
                reason_code="malformed_token",
            )
        kid = kid_value if isinstance(kid_value, str) and kid_value.strip() else None

        keys = await self._signing_keys(kid)
        last_error: AuthenticationError | None = None
        for signing_key in keys:
            try:
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=list(_ALLOWED_ALGORITHMS),
                    audience=self._audience,
                    issuer=self._issuer,
                    options={"require": ["exp"], "verify_signature": True},
                )
                if not isinstance(claims, Mapping):
                    raise AuthenticationError(
                        "Bearer token claims are invalid.",
                        reason_code="invalid_token",
                    )
                return claims
            except ExpiredSignatureError as error:
                raise AuthenticationError(
                    "Bearer token has expired.",
                    reason_code="token_expired",
                ) from error
            except ImmatureSignatureError as error:
                raise AuthenticationError(
                    "Bearer token is not yet valid.",
                    reason_code="token_not_yet_valid",
                ) from error
            except InvalidAudienceError as error:
                raise AuthenticationError(
                    "Bearer token audience is invalid.",
                    reason_code="invalid_audience",
                ) from error
            except InvalidIssuerError as error:
                raise AuthenticationError(
                    "Bearer token issuer is invalid.",
                    reason_code="invalid_issuer",
                ) from error
            except MissingRequiredClaimError as error:
                raise AuthenticationError(
                    "Bearer token is missing a required claim.",
                    reason_code="missing_claim",
                ) from error
            except InvalidSignatureError as error:
                last_error = AuthenticationError(
                    "Bearer token signature is invalid.",
                    reason_code="invalid_signature",
                )
                last_error.__cause__ = error
            except InvalidTokenError as error:
                last_error = AuthenticationError(
                    "Bearer token is invalid.",
                    reason_code="invalid_token",
                )
                last_error.__cause__ = error
            except PyJWTError as error:
                last_error = AuthenticationError(
                    "Bearer token is invalid.",
                    reason_code="invalid_token",
                )
                last_error.__cause__ = error
        if last_error is not None:
            raise last_error
        raise AuthenticationError(
            "Bearer token signing key is unavailable.",
            reason_code="unknown_signing_key",
        )

    async def _signing_keys(self, kid: str | None) -> tuple[_SigningKey, ...]:
        now = self._clock()
        if self._keys is not None and now < self._expires_at:
            matched = _match_signing_keys(self._keys, kid)
            if matched:
                return matched
            # An unknown kid may indicate key rotation; refresh once before rejecting.
            if now - self._last_forced_refresh >= min(float(self._jwks_cache_seconds), 30.0):
                self._last_forced_refresh = now
                await self._refresh_keys(force=True)
            else:
                # A refresh may already be in flight; wait for it and re-check keys.
                async with self._lock:
                    cached_keys = self._keys
                    if cached_keys is not None:
                        matched = _match_signing_keys(cached_keys, kid)
                        if matched:
                            return matched
        else:
            await self._refresh_keys(force=False)

        keys = self._keys
        if keys is None:
            raise AuthenticationError(
                "Signing keys are unavailable.",
                reason_code="jwks_unavailable",
            )
        matched = _match_signing_keys(keys, kid)
        if not matched:
            raise AuthenticationError(
                "Bearer token signing key is unknown.",
                reason_code="unknown_signing_key",
            )
        return matched

    async def _refresh_keys(self, *, force: bool) -> None:
        async with self._lock:
            now = self._clock()
            if not force and self._keys is not None and now < self._expires_at:
                return
            try:
                jwks_url = await self._resolve_jwks_url()
                payload = await self._fetch_json(jwks_url)
                keys = _parse_jwks(payload)
            except AuthenticationError:
                if self._keys is None or self._clock() >= self._expires_at:
                    self._keys = None
                    self._expires_at = 0.0
                raise
            self._keys = keys
            self._expires_at = self._clock() + self._jwks_cache_seconds

    async def _resolve_jwks_url(self) -> str:
        if self._jwks_url is not None:
            return self._jwks_url
        discovery_url = f"{self._issuer}/.well-known/openid-configuration"
        payload = await self._fetch_json(discovery_url)
        configured_issuer = payload.get("issuer")
        if configured_issuer is not None and configured_issuer != self._issuer:
            raise AuthenticationError(
                "Identity provider metadata issuer mismatch.",
                reason_code="jwks_invalid",
            )
        jwks_uri = payload.get("jwks_uri")
        if not isinstance(jwks_uri, str) or not jwks_uri.strip():
            raise AuthenticationError(
                "Identity provider metadata is missing jwks_uri.",
                reason_code="jwks_invalid",
            )
        validated = _validate_remote_url(jwks_uri.strip())
        self._jwks_url = validated
        return validated

    async def _fetch_json(self, url: str) -> Mapping[str, Any]:
        if self._http_fetcher is not None:
            try:
                payload = await self._http_fetcher(url)
            except AuthenticationError:
                raise
            except Exception as error:
                raise AuthenticationError(
                    "Signing keys are unavailable.",
                    reason_code="jwks_unavailable",
                ) from error
        else:
            try:
                payload = await asyncio.to_thread(
                    _default_fetch_json,
                    url,
                    self._fetch_timeout_seconds,
                )
            except AuthenticationError:
                raise
            except Exception as error:
                raise AuthenticationError(
                    "Signing keys are unavailable.",
                    reason_code="jwks_unavailable",
                ) from error
        if not isinstance(payload, Mapping):
            raise AuthenticationError(
                "Identity provider metadata is invalid.",
                reason_code="jwks_invalid",
            )
        return payload

    @staticmethod
    def _reject_incomplete_identity_claims(claims: Mapping[str, Any]) -> None:
        if (
            claims.get("_claim_names")
            or claims.get("_claim_sources")
            or claims.get("hasgroups") is True
        ):
            raise AuthorizationError(
                "Identity claims are incomplete.",
                reason_code="incomplete_identity_claims",
            )

    def _map_claims(self, claims: Mapping[str, Any]) -> UserContext:
        principal_value = claims.get(self._principal_claim)
        if not isinstance(principal_value, str) or not principal_value.strip():
            raise AuthenticationError(
                "Bearer token is missing a principal identifier.",
                reason_code="missing_principal_claim",
            )
        principal_id = principal_value.strip()
        if len(principal_id) > 128:
            raise AuthenticationError(
                "Bearer token principal identifier is invalid.",
                reason_code="invalid_principal_claim",
            )

        roles = _claim_string_set(claims.get(self._roles_claim), self._roles_claim)
        groups = _claim_string_set(claims.get(self._groups_claim), self._groups_claim)
        department = _claim_optional_string(
            claims.get(self._department_claim),
            self._department_claim,
        )

        try:
            return UserContext(
                principal_id=principal_id,
                roles=roles,
                groups=groups,
                department=department,
            )
        except ValidationError as error:
            raise AuthenticationError(
                "Bearer token claims are invalid.",
                reason_code="invalid_claims",
            ) from error


def _match_signing_keys(keys: Sequence[_SigningKey], kid: str | None) -> tuple[_SigningKey, ...]:
    if kid is None:
        return tuple(keys)
    return tuple(key for key in keys if key.kid == kid)


def _parse_jwks(payload: Mapping[str, Any]) -> tuple[_SigningKey, ...]:
    raw_keys = payload.get("keys")
    if not isinstance(raw_keys, list) or not raw_keys:
        raise AuthenticationError("Signing key set is invalid.", reason_code="jwks_invalid")
    keys: list[_SigningKey] = []
    for raw_key in raw_keys:
        if not isinstance(raw_key, Mapping):
            continue
        if raw_key.get("kty") != "RSA":
            continue
        if raw_key.get("use") not in (None, "sig"):
            continue
        if raw_key.get("alg") not in (None, "RS256"):
            continue
        try:
            parsed = PyJWK.from_dict(dict(raw_key)).key
        except PyJWTError:
            continue
        kid_value = raw_key.get("kid")
        kid = kid_value if isinstance(kid_value, str) and kid_value.strip() else None
        keys.append(_SigningKey(kid=kid, key=parsed))
    if not keys:
        raise AuthenticationError(
            "Signing key set contains no usable keys.",
            reason_code="jwks_invalid",
        )
    return tuple(keys)


def _claim_string_set(value: Any, claim_name: str) -> frozenset[str]:
    if value is None:
        return frozenset()
    if isinstance(value, str):
        items: Sequence[Any] = (value,)
    elif isinstance(value, (list, tuple)):
        items = value
    else:
        raise AuthenticationError(
            f"Bearer token {claim_name} claim is invalid.",
            reason_code="invalid_claim_type",
        )
    if len(items) > _MAX_CLAIMS_VALUES:
        raise AuthenticationError(
            f"Bearer token {claim_name} claim is invalid.",
            reason_code="invalid_claim_type",
        )
    result: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise AuthenticationError(
                f"Bearer token {claim_name} claim is invalid.",
                reason_code="invalid_claim_type",
            )
        trimmed = item.strip()
        if not trimmed:
            continue
        if len(trimmed) > _MAX_CLAIM_VALUE_LENGTH:
            raise AuthenticationError(
                f"Bearer token {claim_name} claim is invalid.",
                reason_code="invalid_claim_type",
            )
        result.add(trimmed)
    return frozenset(result)


def _claim_optional_string(value: Any, claim_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise AuthenticationError(
            f"Bearer token {claim_name} claim is invalid.",
            reason_code="invalid_claim_type",
        )
    trimmed = value.strip()
    if not trimmed:
        return None
    if len(trimmed) > _MAX_CLAIM_VALUE_LENGTH:
        raise AuthenticationError(
            f"Bearer token {claim_name} claim is invalid.",
            reason_code="invalid_claim_type",
        )
    return trimmed


def _validate_remote_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme == "https" and parsed.hostname:
        return url.strip()
    if parsed.scheme == "http" and parsed.hostname in _LOOPBACK_HOSTS:
        return url.strip()
    raise AuthenticationError(
        "Authentication metadata URL is not permitted.",
        reason_code="jwks_invalid",
    )


def _default_fetch_json(url: str, timeout_seconds: float) -> Mapping[str, Any]:
    validated = _validate_remote_url(url)
    request = urllib.request.Request(  # noqa: S310
        validated,
        headers={"Accept": "application/json", "User-Agent": "aksara-auth/1.0"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:  # noqa: S310
            status = getattr(response, "status", 200)
            if status != 200:
                raise AuthenticationError(
                    "Signing keys are unavailable.",
                    reason_code="jwks_unavailable",
                )
            body = response.read(_MAX_JWKS_BYTES + 1)
    except AuthenticationError:
        raise
    except (OSError, urllib.error.URLError, ValueError) as error:
        raise AuthenticationError(
            "Signing keys are unavailable.",
            reason_code="jwks_unavailable",
        ) from error
    if len(body) > _MAX_JWKS_BYTES:
        raise AuthenticationError("Signing key set is too large.", reason_code="jwks_invalid")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AuthenticationError(
            "Signing key set is invalid.", reason_code="jwks_invalid"
        ) from error
    if not isinstance(payload, Mapping):
        raise AuthenticationError("Signing key set is invalid.", reason_code="jwks_invalid")
    return payload
