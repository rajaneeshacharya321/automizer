"""Validation and serialization for the PC Continue Campaigns panel."""
import pytest

from pcbridge.overlay.continue_campaigns_view import (
    build_campaign_command,
    build_control_command,
    build_shared_campaign_command,
    parse_prompt_sequence,
)


def test_parse_prompt_sequence_splits_only_delimiter_lines():
    assert parse_prompt_sequence("First task\n---\nSecond task\nwith context") == [
        "First task", "Second task\nwith context"
    ]


def test_parse_prompt_sequence_allows_no_finite_prefix_for_repeat_only():
    assert parse_prompt_sequence("  ") == []


def test_build_campaign_command_preserves_order_repeat_and_limits():
    assert build_campaign_command(
        "Rajaneesh72-ChatGPT",
        "Inspect the code\n---\nRun focused tests",
        "Review the test output",
        7,
        45,
    ) == (
        "/campaign @Rajaneesh72-ChatGPT 7 delay:45 "
        "Inspect the code ||| Run focused tests ||| repeat:Review the test output"
    )


def test_build_campaign_command_supports_repeat_only():
    assert build_campaign_command("Agent-1", "", "Check for new work", 2, 6) == (
        "/campaign @Agent-1 2 delay:6 repeat:Check for new work"
    )


def test_shared_command_applies_one_sequence_to_multiple_agents():
    assert build_shared_campaign_command(
        ["Agent-1", "Agent-2"], "Do this", "", 4, 60
    ) == "/campaign @Agent-1 @Agent-2 4 delay:60 Do this"


def test_campaign_command_can_save_without_starting():
    assert build_campaign_command("Agent-1", "Do this", "", 4, 60, paused=True) == (
        "/campaign @Agent-1 4 paused delay:60 Do this"
    )


@pytest.mark.parametrize(
    "args",
    [
        ("Agent 1", "Do this", "", 1, 6),
        ("Agent-1", "", "", 1, 6),
        ("Agent-1", "Do this", "", 0, 6),
        ("Agent-1", "Do this", "", 1, 5),
        ("Agent-1", "Part one ||| Part two", "", 1, 6),
    ],
)
def test_invalid_campaign_definitions_are_rejected(args):
    with pytest.raises(ValueError):
        build_campaign_command(*args)


def test_control_command_requires_targets_and_known_action():
    assert build_control_command("pause", ["Agent-1", "Agent-2"]) == "/campaign pause @Agent-1 @Agent-2"
    with pytest.raises(ValueError):
        build_control_command("delete", ["Agent-1"])
    with pytest.raises(ValueError):
        build_control_command("resume", [])
