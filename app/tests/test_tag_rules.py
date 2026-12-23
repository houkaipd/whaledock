from __future__ import annotations

from whaledock.config import Config
from whaledock.tag_rules import apply_tag_choice


def cfg():
    return Config.from_mapping(
        {
            **__import__("whaledock.constants", fromlist=["DEFAULT_CONFIG"]).DEFAULT_CONFIG,
            "include_tags": ["black pantyhose", "pantyhose"],
            "exclude_tags": ["text"],
        }
    )


def test_toggle_include_adds_and_removes_and_clears_exclusion():
    original = cfg()
    # Removes an existing include.
    new, message = apply_tag_choice(original, "pantyhose", "toggle_include")
    assert new.include_tags == ["black pantyhose"]
    assert original.include_tags == ["black pantyhose", "pantyhose"]  # not mutated
    # Adds a tag and drops a conflicting exclusion.
    new2, _ = apply_tag_choice(original, "Text", "toggle_include")
    assert "text" in new2.include_tags
    assert "text" not in new2.exclude_tags


def test_toggle_exclude_removes_from_include_and_restores():
    original = cfg()
    new, message = apply_tag_choice(original, "pantyhose", "toggle_exclude")
    assert "pantyhose" not in new.include_tags
    assert "pantyhose" in new.exclude_tags
    assert "pantyhose" in message
    restored, _ = apply_tag_choice(new, "pantyhose", "toggle_exclude")
    assert "pantyhose" not in restored.exclude_tags
    assert restored.include_tags == ["black pantyhose"]
    assert restored.exclude_tags == ["text"]


def test_only_tag_replaces_includes_and_sets_any_mode():
    original = cfg()
    original.tag_match = "all"
    new, _ = apply_tag_choice(original, "black pantyhose", "only")
    assert new.include_tags == ["black pantyhose"]
    assert new.tag_match == "any"
    assert new.exclude_tags == ["text"]


def test_unknown_choice_raises():
    import pytest

    with pytest.raises(ValueError):
        apply_tag_choice(cfg(), "pantyhose", "explode")

