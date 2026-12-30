import time

import jwt
import pytest

from scoped_analyst.tokens import Principal, TokenError, issue, verify

SECRET = "test-secret-" + "x" * 32
PRINCIPAL = Principal(member_id=102, org_id=1, team_id=11, role="employee")
CLAIMS = {"sub": "102", "org_id": 1, "team_id": 11, "role": "employee",
          "aud": "scoped-analyst", "exp": int(time.time()) + 600}


def signed(**changes) -> str:
    claims = {key: value for key, value in (CLAIMS | changes).items() if value != "DROP"}
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_round_trip():
    assert verify(issue(PRINCIPAL, SECRET), SECRET) == PRINCIPAL


def test_missing_team_is_allowed():
    admin = Principal(member_id=101, org_id=1, team_id=None, role="admin")
    assert verify(issue(admin, SECRET), SECRET) == admin


def test_forged_signature():
    with pytest.raises(TokenError):
        verify(issue(PRINCIPAL, "another-secret-" + "y" * 32), SECRET)


def test_expired():
    with pytest.raises(TokenError, match="expired"):
        verify(issue(PRINCIPAL, SECRET, ttl_seconds=-10), SECRET)


def test_wrong_audience():
    with pytest.raises(TokenError, match="[Aa]udience"):
        verify(signed(aud="another-service"), SECRET)


def test_unsigned_token():
    token = jwt.encode(CLAIMS, key=None, algorithm="none")
    with pytest.raises(TokenError):
        verify(token, SECRET)


@pytest.mark.parametrize("claim", ["sub", "exp", "aud", "org_id", "role"])
def test_required_claim(claim):
    with pytest.raises(TokenError):
        verify(signed(**{claim: "DROP"}), SECRET)


@pytest.mark.parametrize("changes", [{"org_id": "1"}, {"org_id": True}, {"team_id": -1},
                                     {"sub": "abc"}, {"role": 7}])
def test_wrong_claim_type(changes):
    with pytest.raises(TokenError):
        verify(signed(**changes), SECRET)


def test_short_secret():
    with pytest.raises(ValueError):
        issue(PRINCIPAL, "short")
