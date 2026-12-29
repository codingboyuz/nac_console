"""Two-step login and directory users, through the API."""

from __future__ import annotations

import time
from typing import Any

import pytest

from app.core import totp
from app.core.rbac import Role
from app.services.ldap_directory import DirectoryUser, LdapUnavailable, parse_group_roles
from tests.conftest import TEST_PASSWORD

API = "/api/v1"


def test_rfc6238_vectors() -> None:
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # RFC 6238, appendix B
    for at, code in ((59, "287082"), (1111111109, "081804"), (20000000000, "353130")):
        assert totp.matching_step(secret, code, now=at) == at // 30
        assert totp.matching_step(secret, code, after=at // 30, now=at) is None
        assert totp.matching_step(secret, code, now=at + 90) is None


def test_group_roles() -> None:
    parsed = parse_group_roles("ADMIN=CN=Net Admins, OU=G,DC=x; operator=cn=ops,dc=x;")
    assert parsed == {"cn=net admins,ou=g,dc=x": Role.ADMIN, "cn=ops,dc=x": Role.OPERATOR}
    for wrong in ("ADMIN", "BOSS=cn=x"):
        with pytest.raises(ValueError, match=r"LDAP_GROUP_ROLES|BOSS"):
            parse_group_roles(wrong)


@pytest.fixture(autouse=True)
def many_logins(settings: Any) -> None:
    """These tests sign in more often than the limit per minute allows."""
    settings.rate_limit_auth = "1000/minute"


async def _login(client: Any, username: str, password: str, code: str | None = None) -> Any:
    body = {"username": username, "password": password, **({"code": code} if code else {})}
    return await client.post(f"{API}/auth/login", json=body)


async def test_two_step_login(client: Any, user_factory: Any) -> None:
    user = await user_factory(Role.OPERATOR)
    token = (await _login(client, user.username, TEST_PASSWORD)).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    async def post(path: str, **body: str) -> Any:
        return await client.post(f"{API}/auth/mfa/{path}", json=body, headers=headers)

    assert (await post("setup", password="wrong")).status_code == 422
    setup = (await post("setup", password=TEST_PASSWORD)).json()
    assert setup["uri"].startswith("otpauth://totp/NAC%20Console%3A")
    secret, step = setup["secret"], int(time.time() // 30)
    assert (await post("enable", code="000000x")).status_code == 422
    # Not on until a code was entered.
    assert (await _login(client, user.username, TEST_PASSWORD)).status_code == 200
    enabled = await post("enable", code=totp.code_at(secret, step - 1))
    codes = enabled.json()["recovery_codes"]
    assert len(set(codes)) == 8

    asked = await _login(client, user.username, TEST_PASSWORD)
    assert (asked.status_code, asked.json()["code"]) == (401, "mfa_required")
    # A wrong password does not tell that there is a second step.
    assert (await _login(client, user.username, "wrong")).json()["code"] == "unauthorized"
    assert (await _login(client, user.username, TEST_PASSWORD, "12345678")).json()[
        "code"
    ] == "mfa_invalid"
    code = totp.code_at(secret, int(time.time() // 30) + 1)
    assert (await _login(client, user.username, TEST_PASSWORD, code)).status_code == 200
    assert (await _login(client, user.username, TEST_PASSWORD, code)).status_code == 401  # used
    assert (await _login(client, user.username, TEST_PASSWORD, codes[0])).status_code == 200
    assert (await _login(client, user.username, TEST_PASSWORD, codes[0])).status_code == 401

    me = (await client.get(f"{API}/auth/me", headers=headers)).json()
    assert me["mfa_enabled"] is True
    assert secret not in str(me)
    assert (await post("disable", password=TEST_PASSWORD, code=codes[1])).status_code == 204
    assert (await _login(client, user.username, TEST_PASSWORD)).status_code == 200


async def test_admin_resets_second_step(client: Any, user_factory: Any, auth_headers: Any) -> None:
    user = await user_factory(Role.OPERATOR)
    token = (await _login(client, user.username, TEST_PASSWORD)).json()["access_token"]
    own = {"Authorization": f"Bearer {token}"}
    setup = await client.post(
        f"{API}/auth/mfa/setup", json={"password": TEST_PASSWORD}, headers=own
    )
    code = totp.code_at(setup.json()["secret"], int(time.time() // 30))
    await client.post(f"{API}/auth/mfa/enable", json={"code": code}, headers=own)
    path = f"{API}/users/{user.id}/mfa"
    assert (await client.delete(path, headers=own)).status_code == 403
    admin = await auth_headers(Role.ADMIN)
    assert (await client.delete(path, headers=admin)).status_code == 204
    assert (await _login(client, user.username, TEST_PASSWORD)).status_code == 200


class FakeDirectory:
    enabled = True
    group_count = 1

    def __init__(self) -> None:
        self.role: Role | None = Role.OPERATOR
        self.down = False
        self.asked: list[str] = []

    async def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        self.asked.append(username)
        if self.down:
            raise LdapUnavailable("down")
        if password != "directory-pass":
            return None
        return DirectoryUser(username, self.role, "Ali Valiyev")


async def test_directory_login(client: Any, app: Any, user_factory: Any) -> None:
    directory = FakeDirectory()
    app.state.services.auth._ldap = directory
    first = await _login(client, "Ali.V", "directory-pass")
    headers = {"Authorization": f"Bearer {first.json()['access_token']}"}
    me = (await client.get(f"{API}/auth/me", headers=headers)).json()
    assert (me["username"], me["role"], me["auth_source"]) == ("ali.v", "OPERATOR", "ldap")

    directory.role = Role.AUDITOR  # moved to another group; other case, same account
    again = await _login(client, "ALI.V", "directory-pass")
    headers = {"Authorization": f"Bearer {again.json()['access_token']}"}
    moved = (await client.get(f"{API}/auth/me", headers=headers)).json()
    assert (moved["id"], moved["role"]) == (me["id"], "AUDITOR")

    change = await client.post(
        f"{API}/users/{me['id']}/password",
        json={"current_password": "x", "new_password": "Another-Pass-2026"},
        headers=headers,
    )
    assert change.status_code == 409
    assert (await _login(client, "ali.v", "wrong")).status_code == 401
    directory.role = None
    assert (await _login(client, "ali.v", "directory-pass")).status_code == 401
    directory.down = True
    assert (await _login(client, "ali.v", "directory-pass")).status_code == 503

    # Local accounts keep working while the directory is down, and are never looked up in it.
    local = await user_factory(Role.ADMIN)
    directory.asked.clear()
    assert (await _login(client, local.username, TEST_PASSWORD)).status_code == 200
    assert (await _login(client, local.username, "directory-pass")).status_code == 401
    assert directory.asked == []
