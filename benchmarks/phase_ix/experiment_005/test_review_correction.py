import pytest

from review_projection_correction import scalar_bound


def test_known_bound_unwraps_without_changing_the_scientific_meaning():
    original = {"value": {"value": 17, "bound": "at_least"}, "scientific_context": {"scope": "one event"}, "unit": "people"}
    result = scalar_bound(original)
    assert result == {"value": 17, "scientific_context": {"scope": "one event", "qualifier": "at least"}, "unit": "people"}
    assert original["value"] == {"value": 17, "bound": "at_least"}


def test_projection_cannot_invent_qualifiers_or_silently_choose_an_operand():
    for value in ({"value": 17}, {"value": 17, "bound": "guess"}, {"value": 17, "bound": "at_least", "other": 5}):
        with pytest.raises(ValueError):
            scalar_bound({"value": value})
    with pytest.raises(ValueError):
        scalar_bound({"value": {"value": 17, "bound": "at_least"}, "scientific_context": {"qualifier": "exact"}})


def test_scalar_inputs_are_unchanged():
    original = {"value": 17, "unit": "people"}
    assert scalar_bound(original) is original
