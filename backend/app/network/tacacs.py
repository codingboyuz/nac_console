"""TACACS+ packets (RFC 8907): the header, the MD5 obfuscation and the bodies a server needs."""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from enum import IntEnum

HEADER = struct.Struct("!BBBBII")
MAX_BODY = 8192
UNENCRYPTED = 0x01
SINGLE_CONNECT = 0x04
NO_ECHO = 0x01
ABORT = 0x01


class Kind(IntEnum):
    AUTHEN = 1
    AUTHOR = 2
    ACCT = 3


class Authen(IntEnum):
    PASS = 1
    FAIL = 2
    GETUSER = 4
    GETPASS = 5
    ERROR = 7


class BadPacket(Exception):
    """Malformed, or obfuscated with another key."""


@dataclass(frozen=True, slots=True)
class Header:
    version: int
    kind: int
    seq: int
    flags: int
    session: int
    length: int

    @classmethod
    def parse(cls, raw: bytes) -> Header:
        header = cls(*HEADER.unpack(raw))
        if header.version >> 4 != 0xC or header.kind not in list(Kind):
            raise BadPacket("not TACACS+")
        if header.length > MAX_BODY:
            raise BadPacket("too long")
        return header


def obfuscate(body: bytes, header: Header, key: bytes) -> bytes:
    """XOR with a chain of MD5 digests; the same call undoes it."""
    seed = struct.pack("!I", header.session) + key + bytes([header.version, header.seq])
    pad = b""
    last = b""
    while len(pad) < len(body):
        last = hashlib.md5(seed + last).digest()  # noqa: S324  # nosec B324 - fixed by the protocol
        pad += last
    return bytes(a ^ b for a, b in zip(body, pad, strict=False))


def pack(header: Header, body: bytes, key: bytes) -> bytes:
    """The answer to ``header``."""
    answer = Header(
        header.version,
        header.kind,
        header.seq + 1,
        header.flags & SINGLE_CONNECT,
        header.session,
        len(body),
    )
    raw = HEADER.pack(
        answer.version, answer.kind, answer.seq, answer.flags, answer.session, answer.length
    )
    return raw + obfuscate(body, answer, key)


class _Reader:
    def __init__(self, body: bytes) -> None:
        self._body = body
        self._at = 0

    def take(self, size: int) -> bytes:
        part = self._body[self._at : self._at + size]
        if len(part) != size:
            raise BadPacket("body is shorter than its lengths (wrong key?)")
        self._at += size
        return part

    def text(self, size: int) -> str:
        return self.take(size).decode("utf-8", "replace")

    def numbers(self, layout: str) -> tuple[int, ...]:
        return struct.unpack(layout, self.take(struct.calcsize(layout)))

    def end(self) -> None:
        if self._at != len(self._body):
            raise BadPacket("body is longer than its lengths (wrong key?)")


@dataclass(frozen=True, slots=True)
class AuthenStart:
    action: int
    authen_type: int  # 1 ASCII, 2 PAP
    service: int
    user: str
    remote: str
    data: bytes

    @classmethod
    def parse(cls, body: bytes) -> AuthenStart:
        r = _Reader(body)
        action, _, authen_type, service, user, port, remote, data = r.numbers("!8B")
        name = r.text(user)
        r.take(port)
        start = cls(action, authen_type, service, name, r.text(remote), r.take(data))
        r.end()
        return start


def parse_continue(body: bytes) -> tuple[str, bool]:
    """(what was typed, aborted)"""
    r = _Reader(body)
    message, data, flags = r.numbers("!HHB")
    text = r.text(message)
    r.take(data)
    r.end()
    return text, bool(flags & ABORT)


def authen_reply(status: Authen, message: str = "", *, echo: bool = True) -> bytes:
    text = message.encode()
    return struct.pack("!BBHH", status, 0 if echo else NO_ECHO, len(text), 0) + text


def _args(r: _Reader, sizes: tuple[int, ...]) -> dict[str, str]:
    """``cmd=show``, ``cmd-arg=version`` ...; repeated names are joined with spaces."""
    found: dict[str, str] = {}
    for size in sizes:
        raw = r.text(size)
        at = min((i for i in (raw.find("="), raw.find("*")) if i > 0), default=-1)
        if at < 0:
            continue
        name, value = raw[:at], raw[at + 1 :]
        found[name] = f"{found[name]} {value}" if name in found else value
    return found


@dataclass(frozen=True, slots=True)
class Request:
    """An authorization request, or an accounting record (then ``flags`` tells which)."""

    user: str
    remote: str
    args: dict[str, str]
    flags: int = 0

    @classmethod
    def parse(cls, body: bytes, *, accounting: bool = False) -> Request:
        r = _Reader(body)
        flags = r.numbers("!B")[0] if accounting else 0
        r.take(4)  # method, level, type, service
        user, port, remote, count = r.numbers("!4B")
        sizes = r.numbers(f"!{count}B") if count else ()
        name = r.text(user)
        r.take(port)
        request = cls(name, r.text(remote), _args(r, sizes), flags)
        r.end()
        return request

    @property
    def command(self) -> str | None:
        """The typed line; None when a shell is opened rather than a command run."""
        if not self.args.get("cmd"):
            return None
        words = f"{self.args['cmd']} {self.args.get('cmd-arg', '')}".split()
        return " ".join(w for w in words if w != "<cr>")


def author_reply(allowed: bool, args: tuple[str, ...] = (), message: str = "") -> bytes:
    raw = [a.encode() for a in args]
    text = message.encode()
    head = struct.pack("!BBHH", 0x01 if allowed else 0x10, len(raw), len(text), 0)
    return head + bytes(len(a) for a in raw) + text + b"".join(raw)


def acct_reply(ok: bool = True) -> bytes:
    return struct.pack("!HHB", 0, 0, 1 if ok else 2)
