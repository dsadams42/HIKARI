"""Shared scientific units for dimensions and distinct reporting counts."""

from pint import UnitRegistry


def scientific_unit_registry(*, autoconvert_offset_to_baseunit: bool = False) -> UnitRegistry:
    units = UnitRegistry(autoconvert_offset_to_baseunit=autoconvert_offset_to_baseunit)
    units.define("person = [person_count] = persons = people")
    units.define("room = [room_count] = rooms")
    units.define("site = [site_count] = sites")
    return units
