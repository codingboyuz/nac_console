"""The real LDAP queries, answered by the in-memory server of ldap3."""

from __future__ import annotations

from typing import Any

import ldap3
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.rbac import Role
from app.services.ldap_directory import LdapDirectory, LdapUnavailable

BASE = "dc=example,dc=test"
SERVICE = f"cn=reader,{BASE}"
ADMINS = f"cn=Admins,ou=groups,{BASE}"
OPERATORS = f"cn=ops,ou=groups,{BASE}"


def _entries() -> dict[str, dict[str, Any]]:
    def person(name: str, password: str, **more: Any) -> dict[str, Any]:
        return {
            "objectClass": "person",
            "sAMAccountName": name,
            "userPassword": password,
            **more,
        }

    return {
        SERVICE: person("reader", "reader-pass"),
        f"cn=Ali,{BASE}": person("ali", "ali-pass", memberOf=[ADMINS], displayName="Ali V"),
        f"cn=Vali,{BASE}": person("vali", "vali-pass"),
        f"cn=Guest,{BASE}": person("guest", "guest-pass"),
        ADMINS: {"objectClass": "group", "cn": "Admins"},
        OPERATORS: {"objectClass": "group", "cn": "ops", "member": [f"cn=Vali,{BASE}"]},
    }


@pytest.fixture
def directory(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> LdapDirectory:
    configured = settings.model_copy(
        update={
            "ldap_url": "ldaps://dc.example.test",
            "ldap_base_dn": BASE,
            "ldap_bind_dn": SERVICE,
            "ldap_bind_password": SecretStr("reader-pass"),
            "ldap_group_roles": f"ADMIN={ADMINS.lower()}; OPERATOR={OPERATORS}",
        }
    )

    def connect(self: LdapDirectory, user: str | None, password: str | None) -> Any:
        connection = ldap3.Connection(
            ldap3.Server("mock"), user, password, client_strategy=ldap3.MOCK_SYNC
        )
        for dn, attributes in _entries().items():
            connection.strategy.add_entry(dn, attributes)
        return connection

    monkeypatch.setattr(LdapDirectory, "_connect", connect)
    return LdapDirectory(configured)


async def test_roles_come_from_either_side_of_the_membership(directory: LdapDirectory) -> None:
    ali = await directory.authenticate("ali", "ali-pass")
    assert ali is not None
    assert (ali.role, ali.full_name) == (Role.ADMIN, "Ali V")
    vali = await directory.authenticate("vali", "vali-pass")
    assert vali is not None
    assert vali.role is Role.OPERATOR
    guest = await directory.authenticate("guest", "guest-pass")
    assert guest is not None
    assert guest.role is None


async def test_refusals(directory: LdapDirectory) -> None:
    for username, password in (
        ("ali", "wrong"),
        ("ali", ""),  # an anonymous bind would succeed
        ("nobody", "x"),
        ("*", "ali-pass"),
        ("ali)(cn=*", "ali-pass"),
    ):
        assert await directory.authenticate(username, password) is None


async def test_check(directory: LdapDirectory) -> None:
    assert await directory.check() == 2
    directory._settings.ldap_bind_password = SecretStr("old")
    with pytest.raises(LdapUnavailable):
        await directory.check()
