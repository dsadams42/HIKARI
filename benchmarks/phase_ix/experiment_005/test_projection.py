"""Regression checks for the narrowly scoped Experiment 005 projection."""

from run_study import scopes, time_role


def test_explicit_alternative_scope_keys_preserve_measurement_text():
    context = {"population_or_inventory_scope": "whole-property operating rooms", "status": "operating"}
    assert scopes(context) == "whole-property operating rooms"
    assert context["status"] == "operating"


def test_scope_projection_does_not_infer_from_labels_or_resolve_conflicts():
    assert scopes({"scope": "whole property", "inventory_scope": "main wing"}) is None
    assert scopes({"measurement_type": "stock", "population": "hotel guests"}) is None
    assert scopes({"scope": " whole property ", "inventory_scope": "whole property"}) == "whole property"


def test_time_projection_never_promotes_publication_date():
    assert time_role({"publication_date": "2026-11-04"}) is None
    assert time_role({"reporting_year": 2026, "publication_date": "2026-11-04"}) == "2026"
