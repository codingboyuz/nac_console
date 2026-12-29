"""Login with lockout, access/refresh issuance, refresh rotation with reuse detection."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis

from app.core import totp
from app.core.config import Settings
from app.core.crypto import CredentialVault
from app.core.database import Database
from app.core.exceptions import (
    Conflict,
    Locked,
    MfaInvalid,
    MfaRequired,
    ServiceUnavailable,
    Unauthorized,
    ValidationFailed,
)
from app.core.security import (
    AccessClaims,
    TokenService,
    hash_password,
    needs_rehash,
    new_opaque_token,
    sha256_hex,
    verify_password,
)
from app.domain.identity import Principal, RequestContext
from app.models.user import RefreshToken, User
from app.repositories.uow import UnitOfWork
from app.repositories.users import RefreshTokenRepository, UserRepository
from app.services.audit_service import AuditService
from app.services.ldap_directory import DirectoryUser, LdapDirectory, LdapUnavailable

_REVOKED_JTI = "auth:revoked:jti:{}"
_VALID_AFTER = "auth:valid_after:{}"
_WS_TICKET = "auth:ws_ticket:{}"
_MFA_PENDING = "auth:mfa_pending:{}"
_USERNAME = re.compile(r"[A-Za-z0-9_.-]{3,64}")  # as for local accounts


@dataclass(frozen=True, slots=True)
class TokenPair:
    access_token: str
    refresh_token: str
    expires_in: int
    token_type: str = "bearer"  # noqa: S105 - OAuth2 token type, not a secret


class AuthService:
    def __init__(
        self,
        settings: Settings,
        db: Database,
        redis: Redis,
        tokens: TokenService,
        audit: AuditService,
        vault: CredentialVault,
        ldap: LdapDirectory,
    ) -> None:
        self._vault = vault
        self._ldap = ldap
        self._settings = settings
        self._db = db
        self._redis = redis
        self._tokens = tokens
        self._audit = audit

    # --- login -------------------------------------------------------------------------
    async def login(
        self, username: str, password: str, ctx: RequestContext, code: str | None = None
    ) -> TokenPair:
        _, pair = await self._sign_in(username, password, ctx, code, issue=True)
        assert pair is not None  # noqa: S101  # nosec B101 - asked for
        return pair

    async def device_login(self, username: str, password: str, ctx: RequestContext) -> User:
        """Sign-in on the command line of a switch (TACACS+). There is one prompt only: with
        two-step login on, the 6 digits are typed right after the password."""
        async with UnitOfWork(self._db) as uow:
            users = uow.repo(UserRepository)
            user = await users.by_username(username) or await users.by_username(username.lower())
        code = None
        if user is not None and user.totp_secret is not None:
            password, code = password[: -totp.DIGITS], password[-totp.DIGITS :]
        user, _ = await self._sign_in(username, password, ctx, code or None, issue=False)
        return user

    async def _sign_in(
        self,
        username: str,
        password: str,
        ctx: RequestContext,
        code: str | None,
        *,
        issue: bool,
    ) -> tuple[User, TokenPair | None]:
        now = datetime.now(UTC)
        async with UnitOfWork(self._db) as uow:
            users = uow.repo(UserRepository)
            user = await users.by_username(username)
            if user is None and self._ldap.enabled:
                # Directories ignore case: "Ali" must not become a second account of "ali",
                # one without the two-step login of the first.
                username = username.lower()
                user = await users.by_username(username)
        if user is not None and user.locked_until and user.locked_until > now:
            await self._audit_login(username, ctx, False, "account locked")
            raise Locked("account temporarily locked after repeated failures")
        # The directory is asked outside of a transaction: it may take seconds to answer.
        person = await self._ask_directory(username, password, user, ctx)
        async with UnitOfWork(self._db) as uow:
            users = uow.repo(UserRepository)
            user = await users.by_username(username, lock=True)
            if user is None and person is not None:
                user = _from_directory(person)
                users.add(user)
                await uow.session.flush()
            local_ok = verify_password(password, user.password_hash if user else None)
            is_local = user is None or user.auth_source == "local"
            valid = local_ok if is_local else person is not None
            if not valid or user is None or not user.is_active:
                if user is not None:
                    self._count_failure(user, now)
                    await uow.commit()
                await self._audit_login(username, ctx, False, "invalid credentials")
                raise Unauthorized("invalid username or password")
            if user.totp_secret is not None:
                if not code:
                    raise MfaRequired("enter the code from your authenticator app")
                if not self._use_code(user, code):
                    self._count_failure(user, now)
                    await uow.commit()
                    await self._audit_login(username, ctx, False, "wrong one-time code")
                    raise MfaInvalid("wrong or already used code")
            if person is not None and person.role is not None and not is_local:
                user.role = person.role  # the groups in the directory decide at every login
                user.full_name = (person.full_name or user.full_name or "")[:128] or None
            user.failed_logins = 0
            user.locked_until = None
            user.last_login_at = now
            if is_local and needs_rehash(user.password_hash):
                user.password_hash = hash_password(password)
            pair = (await self._issue(uow, user, uuid.uuid4(), ctx))[0] if issue else None
            await uow.commit()
        if issue:  # a switch writes its own, more telling record
            await self._audit_login(username, ctx, True, None)
        return user, pair

    async def _ask_directory(
        self, username: str, password: str, user: User | None, ctx: RequestContext
    ) -> DirectoryUser | None:
        """A local account always wins over a directory account of the same name."""
        if not self._ldap.enabled or (user is not None and user.auth_source == "local"):
            return None
        if user is None and not _USERNAME.fullmatch(username):
            return None
        try:
            person = await self._ldap.authenticate(username, password)
        except LdapUnavailable as exc:
            await self._audit_login(username, ctx, False, "directory unavailable")
            raise ServiceUnavailable("the directory server does not answer") from exc
        if person is not None and person.role is None:
            await self._audit_login(username, ctx, False, "no directory group grants access")
            raise Unauthorized("invalid username or password")
        return person

    def _count_failure(self, user: User, now: datetime) -> None:
        user.failed_logins += 1
        if user.failed_logins >= self._settings.login_max_failures:
            user.locked_until = now + timedelta(seconds=self._settings.login_lockout_seconds)
            user.failed_logins = 0

    # --- second factor -----------------------------------------------------------------
    def _use_code(self, user: User, code: str) -> bool:
        """Accepts a code from the app or a recovery code, each of them once."""
        given = totp.clean_code(code)
        secret = self._vault.decrypt(user.totp_secret or "", f"totp:{user.id}").decode()
        step = totp.matching_step(secret, given, user.totp_last_step)
        if step is not None:
            user.totp_last_step = step
            return True
        digest = sha256_hex(given)
        if digest in (user.recovery_codes or []):
            user.recovery_codes = [c for c in user.recovery_codes if c != digest]
            return True
        return False

    async def _check_password(self, user: User, password: str) -> None:
        if user.auth_source == "ldap":
            try:
                ok = await self._ldap.authenticate(user.username, password) is not None
            except LdapUnavailable as exc:
                raise ServiceUnavailable("the directory server does not answer") from exc
        else:
            ok = verify_password(password, user.password_hash)
        if not ok:
            raise ValidationFailed("current password is incorrect")

    async def mfa_setup(self, principal: Principal, password: str) -> tuple[str, str]:
        """A new secret, which counts only once a code from it was entered (``mfa_enable``)."""
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get_or_404(principal.user_id)
        if user.totp_secret is not None:
            raise Conflict("two-step login is already on")
        await self._check_password(user, password)
        secret = totp.new_secret()
        sealed = self._vault.encrypt(secret.encode(), f"totp:{user.id}")
        await self._redis.set(_MFA_PENDING.format(user.id), sealed, ex=600)
        return secret, totp.provisioning_uri(secret, user.username)

    async def mfa_enable(self, principal: Principal, ctx: RequestContext, code: str) -> list[str]:
        sealed = await self._redis.get(_MFA_PENDING.format(principal.user_id))
        if not sealed:
            raise Conflict("start again: the secret has expired")
        secret = self._vault.decrypt(str(sealed), f"totp:{principal.user_id}").decode()
        step = totp.matching_step(secret, totp.clean_code(code))
        if step is None:
            raise ValidationFailed("wrong code: check the clock of the phone")
        codes = totp.new_recovery_codes()
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get_or_404(principal.user_id)
            user.totp_secret, user.totp_last_step = str(sealed), step
            user.recovery_codes = [sha256_hex(c) for c in codes]
            await uow.commit()
        await self._redis.delete(_MFA_PENDING.format(principal.user_id))
        await self._audit.record(
            operation="auth.mfa_enable", success=True, principal=principal, ctx=ctx
        )
        return codes

    async def mfa_disable(
        self, principal: Principal, ctx: RequestContext, password: str, code: str
    ) -> None:
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get_or_404(principal.user_id)
        await self._check_password(user, password)
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get_or_404(principal.user_id)
            if user.totp_secret is None or not self._use_code(user, code):
                raise ValidationFailed("wrong or already used code")
            _clear_mfa(user)
            await uow.commit()
        await self._audit.record(
            operation="auth.mfa_disable", success=True, principal=principal, ctx=ctx
        )

    async def mfa_reset(
        self, principal: Principal, ctx: RequestContext, user_id: uuid.UUID
    ) -> None:
        """An administrator helps a user who lost the phone and the recovery codes."""
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get_or_404(user_id)
            _clear_mfa(user)
            await uow.commit()
        await self.revoke_all_for_user(user_id)
        await self._audit.record(
            operation="auth.mfa_reset",
            success=True,
            principal=principal,
            ctx=ctx,
            result_summary=user.username,
        )

    async def _audit_login(
        self, username: str, ctx: RequestContext, success: bool, reason: str | None
    ) -> None:
        await self._audit.record(
            operation="auth.login", success=success, ctx=ctx, username=username[:64], reason=reason
        )

    async def _issue(
        self, uow: UnitOfWork, user: User, family_id: uuid.UUID, ctx: RequestContext
    ) -> tuple[TokenPair, RefreshToken]:
        access, _ = self._tokens.issue_access(user.id, user.role)
        refresh = new_opaque_token("rt")
        record = RefreshToken(
            user_id=user.id,
            family_id=family_id,
            token_hash=sha256_hex(refresh),
            expires_at=datetime.now(UTC)
            + timedelta(seconds=self._settings.refresh_token_ttl_seconds),
            created_ip=ctx.source_ip,
            user_agent=(ctx.user_agent or "")[:255] or None,
        )
        uow.repo(RefreshTokenRepository).add(record)
        await uow.session.flush()
        return TokenPair(access, refresh, self._tokens.access_ttl), record

    # --- refresh rotation ---------------------------------------------------------------
    async def refresh(self, refresh_token: str, ctx: RequestContext) -> TokenPair:
        now = datetime.now(UTC)
        async with UnitOfWork(self._db) as uow:
            tokens = uow.repo(RefreshTokenRepository)
            record = await tokens.by_hash(sha256_hex(refresh_token))
            if record is None:
                raise Unauthorized("invalid refresh token")
            if record.revoked_at is not None:
                # Reuse of a rotated token: assume theft, kill the whole family.
                await tokens.revoke_family(record.family_id, now)
                await uow.commit()
                await self._audit.record(
                    operation="auth.refresh_reuse_detected",
                    success=False,
                    ctx=ctx,
                    extra={"user_id": str(record.user_id), "family_id": str(record.family_id)},
                )
                raise Unauthorized("refresh token reuse detected; session revoked")
            if record.expires_at <= now:
                raise Unauthorized("refresh token expired")
            user = await uow.repo(UserRepository).get(record.user_id)
            if user is None or not user.is_active:
                raise Unauthorized("user disabled")
            pair, new_record = await self._issue(uow, user, record.family_id, ctx)
            record.revoked_at = now
            record.replaced_by_id = new_record.id
            await uow.commit()
        return pair

    # --- logout / revocation -------------------------------------------------------------
    async def logout(self, claims: AccessClaims, refresh_token: str | None) -> None:
        await self.revoke_access(claims)
        if not refresh_token:
            return
        async with UnitOfWork(self._db) as uow:
            tokens = uow.repo(RefreshTokenRepository)
            record = await tokens.by_hash(sha256_hex(refresh_token))
            if record is not None and record.user_id == claims.user_id:
                await tokens.revoke_family(record.family_id, datetime.now(UTC))
                await uow.commit()

    async def revoke_access(self, claims: AccessClaims) -> None:
        ttl = int((claims.expires_at - datetime.now(UTC)).total_seconds()) + 1
        if ttl > 0:
            await self._redis.set(_REVOKED_JTI.format(claims.jti), "1", ex=ttl)

    async def revoke_all_for_user(self, user_id: uuid.UUID) -> None:
        """Invalidate every access token issued before now and all refresh tokens."""
        now = datetime.now(UTC)
        await self._redis.set(
            _VALID_AFTER.format(user_id),
            str(int(now.timestamp() * 1000)),
            ex=self._settings.access_token_ttl_seconds + 5,
        )
        async with UnitOfWork(self._db) as uow:
            await uow.repo(RefreshTokenRepository).revoke_user(user_id, now)
            await uow.commit()

    # --- WebSocket tickets ---------------------------------------------------------------
    async def issue_ws_ticket(self, principal: Principal) -> str:
        """Single-use, short-lived ticket so long-lived JWTs never appear in WebSocket URLs."""
        ticket = new_opaque_token("wst")
        await self._redis.set(
            _WS_TICKET.format(sha256_hex(ticket)),
            str(principal.user_id),
            ex=self._settings.ws_ticket_ttl_seconds,
        )
        return ticket

    async def redeem_ws_ticket(self, ticket: str) -> Principal:
        user_id = await self._redis.getdel(_WS_TICKET.format(sha256_hex(ticket)))
        if not user_id:
            raise Unauthorized("invalid or expired WebSocket ticket")
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get(uuid.UUID(str(user_id)))
        if user is None or not user.is_active:
            raise Unauthorized("user disabled")
        return Principal(
            user.id,
            user.username,
            user.role,
            frozenset(uuid.UUID(g) for g in user.group_scope or []),
            is_service_account=user.is_service_account,
        )

    # --- per-request authentication ---------------------------------------------------
    async def authenticate(self, access_token: str) -> tuple[Principal, AccessClaims]:
        claims = self._tokens.decode_access(access_token)
        if await self._redis.exists(_REVOKED_JTI.format(claims.jti)):
            raise Unauthorized("token revoked")
        valid_after = await self._redis.get(_VALID_AFTER.format(claims.user_id))
        if valid_after and int(claims.issued_at.timestamp() * 1000) < int(valid_after):
            raise Unauthorized("token revoked")
        async with UnitOfWork(self._db) as uow:
            user = await uow.repo(UserRepository).get(claims.user_id)
        if user is None or not user.is_active:
            raise Unauthorized("user disabled")
        principal = Principal(
            user_id=user.id,
            username=user.username,
            role=user.role,  # current DB role wins over the token claim
            group_scope=frozenset(uuid.UUID(g) for g in (user.group_scope or [])),
            token_jti=claims.jti,
            is_service_account=user.is_service_account,
        )
        return principal, claims


def _clear_mfa(user: User) -> None:
    user.totp_secret, user.totp_last_step, user.recovery_codes = None, 0, []


def _from_directory(person: DirectoryUser) -> User:
    return User(
        username=person.username,
        full_name=(person.full_name or "")[:128] or None,
        password_hash=hash_password(new_opaque_token("ldap")),  # nobody knows it
        role=person.role,
        is_active=True,
        auth_source="ldap",
        failed_logins=0,
        totp_last_step=0,
    )
