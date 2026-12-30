"""Commands of a live terminal as the audit log sees them."""

from __future__ import annotations

import pytest

from app.domain.commands.trail import CommandTrail


def _typed(trail: CommandTrail, prompt: str, echo: str) -> list[str]:
    assert trail.screen(prompt + echo) == []
    trail.keys("\r")
    return trail.screen("\r\n")


@pytest.mark.parametrize(
    "prompt",
    [
        "SW1#",
        "SW1>",
        "SW1(config-if)#",
        "sw 1".replace(" ", "-") + "# ",
        "<HUAWEI>",
        "[~SW-GE1/0/1]",
    ],
)
def test_prompts_of_all_vendors(prompt: str) -> None:
    assert _typed(CommandTrail(), prompt, "show version") == ["show version"]


def test_corrections_and_completion_are_read_from_the_screen() -> None:
    trail = CommandTrail()
    assert _typed(trail, "SW1#", "shoq\b \bw ver") == ["show ver"]
    # Tab: IOS repeats the prompt with the completed word on a new line.
    trail.screen("SW1#sh run\r\nSW1#")
    assert _typed(trail, "", "show running-config") == ["show running-config"]
    assert _typed(trail, "SW1#", "show clock\x1b[5D\x1b[Kvlan") == ["show vlan"]
    assert _typed(trail, "SW1#", "abc\x1b[31m\r\x1b[4C\x1b[1Pd") == ["dc"]


def test_passwords_and_output_are_not_commands() -> None:
    trail = CommandTrail()
    assert _typed(trail, "SW1>", "enable") == ["enable"]
    trail.screen("Password: ")
    trail.keys("s3cret\r")
    assert trail.screen("\r\nSW1#") == []
    fresh = CommandTrail()
    assert fresh.screen("SW1#not entered by anyone\r\n") == []
    assert _typed(fresh, "SW1#", "") == []


def test_pasted_lines_are_all_seen() -> None:
    trail = CommandTrail()
    trail.screen("SW1#")
    trail.keys("conf t\rvlan 30\rend\r")
    shown = "conf t\r\nEnter configuration commands.\r\nSW1(config)#vlan 30\r\n"
    assert trail.screen(shown + "SW1(config-vlan)#end\r\nSW1#") == ["conf t", "vlan 30", "end"]


def test_endless_lines_stay_bounded() -> None:
    trail = CommandTrail()
    trail.keys("\r")
    (command,) = trail.screen("SW1#" + "x" * 50_000 + "\x1b[" + "1" * 100 + "\r\n")
    assert len(command) <= 1000
