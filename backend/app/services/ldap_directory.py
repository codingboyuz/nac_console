"""Console logins against Active Directory or another LDAP server.

The service account finds the user, the user's own password is checked by a bind as that user, and
the groups decide the role. Passwords are never stored or logged.
"""

from __future__ import annotations

import asyncio
import ssl
from dataclasses import dataclass
from typing import Any

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.rbac import Role

log = get_logger(__name__)
_STRONGEST = (Role.ADMIN, Role.NETWORK_ADMIN, Role.OPERATOR, Role.AUDITOR, Role.READ_ONLY)
_TIMEOUT = 5


class LdapUnavailable(Exception):
    """The directory could not be asked; says nothing about the password."""


@dataclass(frozen=True, slots=True)
class DirectoryUser:
    username: str
    role: Role | None  # None: the password is right but no group grants access
    full_name: str | None = None
    email: str | None = None


def parse_group_roles(spec: str) -> dict[str, Role]:
    """``ROLE=group DN; ROLE=group DN``. The role comes first because a DN has ``=`` itself."""
    roles: dict[str, Role] = {}
    for item in filter(None, (part.strip() for part in spec.split(";"))):
        role, sep, group = item.partition("=")
        if not sep or not group.strip():
            raise ValueError("LDAP_GROUP_ROLES entries must look like 'ADMIN=cn=admins,dc=x'")
        roles[_dn(group)] = Role(role.strip().upper())
    return roles


def _dn(value: str) -> str:
    return ",".join(part.strip() for part in value.strip().lower().split(","))


def strongest(roles: set[Role]) -> Role | None:
    return next((r for r in _STRONGEST if r in roles), None)


class LdapDirectory:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._roles = parse_group_roles(settings.ldap_group_roles)

    @property
    def enabled(self) -> bool:
        return bool(self._settings.ldap_url and self._settings.ldap_base_dn)

    async def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        """None: unknown user or wrong password."""
        if not password:  # LDAP takes an empty password as an anonymous bind, which succeeds
            return None
        return await asyncio.to_thread(self._authenticate, username, password)

    async def check(self) -> int:
        """Tests the connection and the service account; returns how many of the groups exist."""
        return await asyncio.to_thread(self._check)

    def _server(self) -> Any:
        import ldap3

        s = self._settings
        tls = ldap3.Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=s.ldap_ca_file or None)
        return ldap3.Server(s.ldap_url, tls=tls, connect_timeout=_TIMEOUT, get_info=ldap3.NONE)

    def _connect(self, user: str | None, password: str | None) -> Any:
        import ldap3

        plain = not str(self._settings.ldap_url).lower().startswith("ldaps://")
        connection = ldap3.Connection(
            self._server(), user, password, receive_timeout=_TIMEOUT, read_only=True
        )
        connection.open()
        if plain and self._settings.ldap_starttls and not connection.start_tls():
            raise LdapUnavailable("StartTLS was refused")
        return connection

    def _service(self) -> Any:
        s = self._settings
        secret = s.ldap_bind_password.get_secret_value() if s.ldap_bind_password else None
        connection = self._connect(s.ldap_bind_dn or None, secret)
        if not connection.bind():
            raise LdapUnavailable("the service account was refused")
        return connection

    def _authenticate(self, username: str, password: str) -> DirectoryUser | None:
        from ldap3.core.exceptions import LDAPException
        from ldap3.utils.conv import escape_filter_chars

        s = self._settings
        try:
            service = self._service()
            try:
                query = s.ldap_user_filter.replace("{username}", escape_filter_chars(username))
                service.search(
                    s.ldap_base_dn,
                    query,
                    attributes=["memberOf", "displayName", "mail"],
                    size_limit=2,
                )
                entries = [e for e in service.response or [] if e.get("type") == "searchResEntry"]
                if len(entries) != 1:  # none, or a filter that does not name one person
                    return None
                entry = entries[0]
                person = self._connect(entry["dn"], password)
                try:
                    if not person.bind():
                        return None
                finally:
                    person.unbind()
                groups = {_dn(g) for g in _values(entry, "memberOf")}
                groups |= self._groups_of(service, entry["dn"])
            finally:
                service.unbind()
        except (LDAPException, OSError, ssl.SSLError) as exc:
            log.warning("ldap_failed", error=type(exc).__name__)
            raise LdapUnavailable(type(exc).__name__) from exc
        return DirectoryUser(
            username=username,
            role=strongest({role for group, role in self._roles.items() if group in groups}),
            full_name=next(iter(_values(entry, "displayName")), None),
            email=next(iter(_values(entry, "mail")), None),
        )

    def _groups_of(self, service: Any, user_dn: str) -> set[str]:
        """Groups that list their members (OpenLDAP); in AD also groups inside groups."""
        from ldap3.utils.conv import escape_filter_chars

        found: set[str] = set()
        dn = escape_filter_chars(user_dn)
        nested = f"(member:1.2.840.113556.1.4.1941:={dn})"
        for group in self._roles:
            for query in (f"(|(member={dn})(uniqueMember={dn}))", nested):
                service.search(group, query, search_scope="BASE", attributes=["cn"])
                if any(e.get("type") == "searchResEntry" for e in service.response or []):
                    found.add(group)
                    break
        return found

    def _check(self) -> int:
        from ldap3.core.exceptions import LDAPException

        try:
            service = self._service()
            try:
                found = 0
                for group in self._roles:
                    service.search(group, "(objectClass=*)", search_scope="BASE", attributes=["cn"])
                    found += any(e.get("type") == "searchResEntry" for e in service.response or [])
                return found
            finally:
                service.unbind()
        except (LDAPException, OSError, ssl.SSLError) as exc:
            raise LdapUnavailable(f"{type(exc).__name__}: {exc}"[:200]) from exc

    @property
    def group_count(self) -> int:
        return len(self._roles)


def _values(entry: dict[str, Any], name: str) -> list[str]:
    raw = (entry.get("attributes") or {}).get(name) or []
    return [str(v) for v in (raw if isinstance(raw, list | tuple) else [raw])]
