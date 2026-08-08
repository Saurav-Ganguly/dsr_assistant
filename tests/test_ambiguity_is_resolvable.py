"""An ambiguity refusal must say how to settle it, not only that it refuses.

The bug this guards against had no failing test and no error in the log. Asked what a
horticulture rate included, the model called get_rate_analysis("2.34"), got back
"Ask which schedule is meant", and - having already learnt from its own search that the
item was horticulture - had no instruction covering that case. It repeated the identical
call until the round budget ran out and the user got no answer at all.

Refusing to guess is still the point. What was missing was the other branch: a caller
that has actually retrieved the schedule can name it.
"""

import pytest

from app import tools

# 2.34 is a rate analysis in two books, 5.3 an item in three, 12 a chapter in three.
AMBIGUOUS_CALLS = [
    ("get_item", lambda: tools.get_item("5.3")),
    ("get_rate_analysis", lambda: tools.get_rate_analysis("2.34")),
    ("browse_chapter", lambda: tools.browse_chapter("12")),
    ("check_rate", lambda: tools.check_rate("5.3", 11505.50)),
]


@pytest.mark.parametrize("name,call", AMBIGUOUS_CALLS, ids=[n for n, _ in AMBIGUOUS_CALLS])
def test_ambiguous_error_names_the_trade_keys_to_retry_with(name, call, has_db):
    result = call()
    assert result.get("ambiguous") is True, f"{name} did not return ambiguous"

    error = result["error"]
    assert "trade" in error, f"{name} error never mentions the trade parameter: {error!r}"

    keys = {c["trade"] for c in result["candidates"]}
    for key in keys:
        assert key in error, f"{name} error omits candidate {key!r}: {error!r}"


def test_naming_the_trade_actually_resolves_the_analysis(has_db):
    """The remedy the error advertises has to work, or it is worse than silence."""
    ambiguous = tools.get_rate_analysis("2.34")
    assert ambiguous["ambiguous"] is True

    resolved = tools.get_rate_analysis("2.34", trade="hort")
    assert not resolved.get("ambiguous")
    assert resolved["trade"] == "hort"
    assert resolved["schedule_rate"] == 113.70


def test_prompt_forbids_repeating_an_ambiguous_call_unchanged(has_db):
    """The loop was a prompt gap as much as a message gap, so pin the instruction."""
    from app import agent

    prompt = agent.SYSTEM_PROMPT
    assert "Never repeat a call that returned ambiguous" in prompt
