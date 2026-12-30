"""Command history of a live terminal, read from the screen for the audit log.

The switch's echo is read instead of the keys: it contains what Tab and the arrow keys
completed, and it never contains a password typed at a password prompt.
"""

from __future__ import annotations

import re

_PROMPT = re.compile(
    r"^(?:<[^<>\s]+>|\[[^\[\]\s]+\]|[\w.:/~@-]+(?:\([^()]*\))?[>#])\s*(?P<command>.*)$"
)
# Cursor and erase sequences; anything else that starts with ESC only sets colours or modes.
_ESCAPE = re.compile(r"\x1b(?:\[(?P<args>[0-9;?]*)(?P<final>[@-~])|[^\[])")
_MAX_LINE = 1000
_MAX_PENDING = 1000


class CommandTrail:
    def __init__(self) -> None:
        self._line: list[str] = []
        self._cursor = 0
        self._entered = 0
        self._escape = ""

    def keys(self, data: str) -> None:
        """The user sent this; only Enter matters, the text itself is not looked at."""
        self._entered = min(_MAX_PENDING, self._entered + len(re.findall(r"\r\n?|\n", data)))

    def screen(self, data: str) -> list[str]:
        """The switch printed this; returns the commands it completes."""
        commands = []
        for char in data:
            if self._escape:
                self._sequence(char)
            elif char == "\x1b":
                self._escape = char
            elif char == "\n":
                command = self._finish()
                if command:
                    commands.append(command)
            elif char == "\r":
                self._cursor = 0
            elif char == "\b":
                self._cursor = max(0, self._cursor - 1)
            elif char.isprintable() and self._cursor < _MAX_LINE:
                self._line[self._cursor : self._cursor + 1] = [char]
                self._cursor += 1
        return commands

    def _sequence(self, char: str) -> None:
        self._escape += char
        match = _ESCAPE.fullmatch(self._escape)
        if match is None:
            if len(self._escape) > 32:
                self._escape = ""
            return
        self._escape = ""
        args = match["args"] or ""
        count = int(args) if args.isdecimal() else 0
        steps = max(1, min(count, _MAX_LINE))
        if match["final"] == "D":
            self._cursor = max(0, self._cursor - steps)
        elif match["final"] == "C":
            self._cursor = min(len(self._line), self._cursor + steps)
        elif match["final"] == "K" and count == 0:
            del self._line[self._cursor :]
        elif match["final"] == "P":
            del self._line[self._cursor : self._cursor + steps]
        elif match["final"] == "@":
            self._line[self._cursor : self._cursor] = [" "] * steps

    def _finish(self) -> str | None:
        line = "".join(self._line).strip()
        self._line, self._cursor = [], 0
        match = _PROMPT.match(line) if self._entered else None
        if match is None:
            return None
        self._entered -= 1
        return match["command"].strip() or None
