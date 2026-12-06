"""Shared scientific units for dimensions and distinct reporting counts."""

from pint import UnitRegistry

_SCIENTIFIC_COUNT_UNITS = {
    "person": ("person_count", "persons", "people"),
    "room": ("room_count", "rooms"),
    "site": ("site_count", "sites"),
}


def scientific_unit_conventions() -> dict[str, object]:
    """Describe the units the executable scientific registry can actually interpret."""
    return {
        "registry": "Pint with HIKARI count dimensions",
        "count_units": {
            unit: {"dimension": dimension, "aliases": aliases}
            for unit, (dimension, *aliases) in _SCIENTIFIC_COUNT_UNITS.items()
        },
        "physical_unit_examples": ("meter", "kilogram", "day", "meter / second"),
        "dimensionless_unit_examples": ("dimensionless", "percent"),
        "usage": (
            "Use a single Pint unit expression. Multiplication, division, and powers can compose units. "
            "Addition, subtraction, ranges, hyphenated display labels, and free-text measurement names "
            "do not belong in unit expressions. For person counts, use person and preserve the population "
            "and scope in the scientific field, evidence, and validation guidance. When no supported count "
            "unit represents a subject, retain its meaning in the field and use type, bounds, or evidence "
            "checks without a target unit. Dimensionless is for genuinely dimensionless values."
        ),
    }


def scientific_unit_registry(*, autoconvert_offset_to_baseunit: bool = False) -> UnitRegistry:
    units = UnitRegistry(autoconvert_offset_to_baseunit=autoconvert_offset_to_baseunit)
    for unit, (dimension, *aliases) in _SCIENTIFIC_COUNT_UNITS.items():
        units.define(" = ".join((unit, f"[{dimension}]", *aliases)))
    return units
