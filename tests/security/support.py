"""Shared helpers for security-focused tests."""

from __future__ import annotations

import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt.algorithms import RSAAlgorithm

DROP: object = object()


@dataclass(frozen=True, slots=True)
class JwtKeys:
    private_key: Any
    public_jwk: dict[str, Any]
    kid: str


def generate_jwt_keys(kid: str = "test-key-1") -> JwtKeys:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(RSAAlgorithm.to_jwk(private_key.public_key()))
    jwk.update({"kid": kid, "use": "sig", "alg": "RS256"})
    return JwtKeys(private_key=private_key, public_jwk=jwk, kid=kid)


@dataclass(frozen=True, slots=True)
class TokenFactory:
    keys: JwtKeys
    issuer: str = "https://issuer.aksara.test"
    audience: str = "aksara-api"

    def token(self, *, kid: str | None = None, **overrides: Any) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "iss": self.issuer,
            "aud": self.audience,
            "sub": "user-synthetic-001",
            "roles": ["employee"],
            "groups": [],
            "department": "operations",
            "iat": now,
            "nbf": now,
            "exp": now + 300,
        }
        claims.update(overrides)
        for key in [name for name, value in claims.items() if value is DROP]:
            del claims[key]
        return jwt.encode(
            claims,
            self.keys.private_key,
            algorithm="RS256",
            headers={"kid": kid or self.keys.kid},
        )


@dataclass
class FakeJwksFetcher:
    keys: dict[str, dict[str, Any]] = field(default_factory=dict)
    issuer: str = "https://issuer.aksara.test"
    jwks_uri: str = "https://issuer.aksara.test/.well-known/jwks.json"
    calls: list[str] = field(default_factory=list)
    fail: bool = False

    async def __call__(self, url: str) -> Mapping[str, Any]:
        self.calls.append(url)
        if self.fail:
            raise OSError("signing endpoint unreachable")
        if url.endswith("/.well-known/openid-configuration"):
            return {"issuer": self.issuer, "jwks_uri": self.jwks_uri}
        if url == self.jwks_uri:
            return {"keys": list(self.keys.values())}
        raise OSError(f"unexpected url {url}")

    def add(self, keys: JwtKeys) -> None:
        self.keys[keys.kid] = keys.public_jwk


@dataclass
class FakeClock:
    now: float = 1_000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds
