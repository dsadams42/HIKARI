"""Scientist-confirmed observation fields and their tabular representation."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, SerializerFunctionWrapHandler, model_serializer, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN

OUTPUT_DESIGN_KEY = "output_design"
ColumnName = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=80)]


class OutputField(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    name: ColumnName
    data_type: Literal["string", "integer", "number", "boolean"]
    description: str = Field(default="", max_length=500)
    historical_column: str | None = Field(default=None, min_length=1, max_length=180)
    include_source: bool = True
    required: bool | None = None

    @model_serializer(mode="wrap")
    def serialize_legacy_field(self, serialize: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data = serialize(self)
        if self.required is None:
            data.pop("required", None)
        return data

    @property
    def source_column(self) -> str:
        return f"{self.name}_source"


class OutputDesign(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)
    entity_id_column: ColumnName | None = "entity_id"
    historical_entity_column: str | None = Field(default=None, min_length=1, max_length=180)
    fields: tuple[OutputField, ...] = Field(min_length=1, max_length=24)
    scope_note: str = Field(default="", max_length=1500)

    @model_validator(mode="after")
    def validate_columns(self) -> OutputDesign:
        if len(set(self.columns)) != len(self.columns):
            raise ValueError("Output columns and their generated source columns must have distinct names.")
        mapped = [field.historical_column or field.name for field in self.fields]
        if len(mapped) != len(set(mapped)):
            raise ValueError("Map a historical measurement column to at most one output field.")
        return self

    @property
    def columns(self) -> tuple[str, ...]:
        columns = [self.entity_id_column] if self.entity_id_column else []
        for field in self.fields:
            columns.append(field.name)
            if field.include_source:
                columns.append(field.source_column)
        return tuple(columns)

    def measurement_schema(self) -> dict[str, Any]:
        # Extraction and scientific review can operate on individual fields before a row is complete.
        return {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {
                field.name: {"type": field.data_type, **({"description": field.description} if field.description else {})}
                for field in self.fields
            },
            "required": [],
            "additionalProperties": False,
        }

    def required_measurements(self, previous: tuple[str, ...]) -> tuple[str, ...]:
        """Apply explicit choices, retaining coverage for fields with legacy unspecified roles."""
        required = set(previous)
        return tuple(field.name for field in self.fields if (
            field.required if field.required is not None else field.name in required
        ))

    def export_schema(self) -> dict[str, Any]:
        schema = self.measurement_schema()
        measurements = schema["properties"]
        properties = {self.entity_id_column: {"type": "string"}} if self.entity_id_column else {}
        dependencies = {}
        for field in self.fields:
            properties[field.name] = measurements[field.name]
            if field.include_source:
                properties[field.source_column] = {
                    "type": "array", "minItems": 1,
                    "items": {"type": "object", "required": ["source_uri", "fragment_id", "locator"]},
                }
                dependencies[field.name] = [field.source_column]
        return {
            **schema, "properties": properties, "dependentRequired": dependencies,
            "required": [self.entity_id_column] if self.entity_id_column else [],
        }

    def attributes(self) -> list[dict[str, str]]:
        return [
            {"name": item.name, "description": item.description or item.name, "json_type": item.data_type}
            for item in self.fields
        ]
