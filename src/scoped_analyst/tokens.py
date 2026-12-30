"""Identity tokens. The gateway trusts only what a verified token says."""

import time
from dataclasses import dataclass

import jwt

AUDIENCE = "scoped-analyst"
ALGORITHM = "HS256"
MIN_SECRET_BYTES = 32
REQUIRED_CLAIMS = ["sub", "exp", "aud", "org_id", "role"]


class TokenError(Exception):
    """The token is not valid."""


@dataclass(frozen=True)
class Principal:
    member_id: int
    org_id: int
    team_id: int | None
    role: str


def check_secret(secret: str) -> None:
    if len(secret.encode()) < MIN_SECRET_BYTES:
        raise ValueError(f"the token secret must have at least {MIN_SECRET_BYTES} bytes")


def issue(principal: Principal, secret: str, ttl_seconds: int = 3600) -> str:
    check_secret(secret)
    now = int(time.time())
    claims = {
        "sub": str(principal.member_id),
        "org_id": principal.org_id,
        "team_id": principal.team_id,
        "role": principal.role,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def _id(value: object) -> int:
    if type(value) is not int or value <= 0:
        raise TokenError("invalid token: an id claim is not a positive integer")
    return value


def verify(token: str, secret: str) -> Principal:
    check_secret(secret)
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            audience=AUDIENCE,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.InvalidTokenError as error:
        raise TokenError(f"invalid token: {error}") from error
    subject = claims["sub"]
    if not subject.isdecimal() or not isinstance(claims["role"], str):
        raise TokenError("invalid token: sub or role has the wrong form")
    team_id = claims.get("team_id")
    return Principal(
        member_id=_id(int(subject)),
        org_id=_id(claims["org_id"]),
        team_id=None if team_id is None else _id(team_id),
        role=claims["role"],
    )
