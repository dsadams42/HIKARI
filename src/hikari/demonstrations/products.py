"""Named historical products and their learner-safe, declarative representation."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from hikari.core.contracts import IDENTIFIER_PATTERN
from hikari.core.redaction import is_sensitive_key, redact_text
from hikari.demonstrations.sources import safe_snapshot_path

if TYPE_CHECKING:
    from hikari.demonstrations.models import ProjectDemonstration

ProductKind = Literal["table", "geographic_vector", "report"]
ProductFormat = Literal["csv", "json", "parquet", "geojson", "geoparquet", "md", "txt", "pdf"]
ProductName = Annotated[str, Field(pattern=IDENTIFIER_PATTERN, max_length=64)]
ProductFieldName = Annotated[str, Field(min_length=1, max_length=128)]
ProductFields = Annotated[tuple[ProductFieldName, ...], Field(max_length=16)]
RelationKind = Literal[
    "foreign_key", "scientific_correspondence", "derived_from", "shared_entity",
    "temporal", "spatial", "unresolved",
]
PRODUCT_BUNDLE_FILENAME = "products.json"
PRODUCT_PROJECTION_SHA256 = "training_product_projection_sha256"
_URL = re.compile(r"https?://[^\s<>\x22]+", re.IGNORECASE)
_COORDINATE = re.compile(
    r"(?:^|[^a-z])(?:lat|latitude|lon|lng|long|longitude|coordinates?|geometry|geom|"
    r"geocode|geohash|northing|easting|bbox|wkt|wkb|gps)(?:$|[^a-z])"
)
_GEOMETRY_TEXT = re.compile(
    r"\b(?:POINT|LINESTRING|POLYGON|MULTIPOINT|MULTILINESTRING|MULTIPOLYGON|GEOMETRYCOLLECTION)"
    r"\s*(?:Z|M|ZM)?\s*\(", re.IGNORECASE,
)
_COORDINATE_TEXT = re.compile(r"^\s*[\[(]?\s*[+-]?\d+\.\d{3,}\s*[,; ]\s*[+-]?\d+\.\d{3,}\s*[\])]?[ ]*$")


class ProductModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProductDeclaration(ProductModel):
    name: ProductName
    path: str = Field(min_length=1, max_length=255)
    kind: ProductKind
    primary_key: ProductFields = ()
    sensitive_fields: ProductFields = ()

    @field_validator("path")
    @classmethod
    def portable_path(cls, path: str) -> str:
        if safe_snapshot_path(path) != path or any(ord(character) < 32 or character == ":" for character in path):
            raise ValueError("Product paths must be portable relative file paths.")
        return path


class ProductRelationship(ProductModel):
    kind: RelationKind
    source: ProductName
    target: ProductName
    source_keys: ProductFields = ()
    target_keys: ProductFields = ()
    cardinality: Literal["one_to_one", "one_to_many", "many_to_one", "many_to_many"] | None = None

    @model_validator(mode="after")
    def coherent_endpoints(self) -> ProductRelationship:
        if self.source == self.target:
            raise ValueError("A product relationship must connect distinct products.")
        for fields in (self.source_keys, self.target_keys):
            if len(fields) != len(set(fields)):
                raise ValueError("Relationship keys cannot repeat a field.")
        if len(self.source_keys) != len(self.target_keys):
            raise ValueError("Relationship key pairs must have equal field counts.")
        if self.kind == "foreign_key" and (not self.source_keys or self.cardinality not in {"one_to_one", "many_to_one", None}):
            raise ValueError("A foreign key connects source fields to one known target key.")
        if self.kind == "unresolved" and (self.source_keys or self.cardinality):
            raise ValueError("An unresolved association cannot assert resolved keys or cardinality.")
        return self


class ProductBundleDeclaration(ProductModel):
    schema_version: Literal[1] = 1
    products: tuple[ProductDeclaration, ...] = Field(min_length=1, max_length=8)
    relationships: tuple[ProductRelationship, ...] = Field(default=(), max_length=24)

    @model_validator(mode="after")
    def known_products(self) -> ProductBundleDeclaration:
        by_name = {product.name: product for product in self.products}
        if len(by_name) != len(self.products) or len({p.path.casefold() for p in self.products}) != len(self.products):
            raise ValueError("Product names and portable paths must be distinct.")
        if len({r.model_dump_json() for r in self.relationships}) != len(self.relationships):
            raise ValueError("Declare each product relationship at most once.")
        for product in self.products:
            for fields in (product.primary_key, product.sensitive_fields):
                if len(fields) != len(set(fields)):
                    raise ValueError("Product declarations cannot repeat a field in a key or sensitivity list.")
        for link in self.relationships:
            if link.source not in by_name or link.target not in by_name:
                raise ValueError("Relationships must name declared products.")
            if link.kind == "foreign_key" and link.target_keys != by_name[link.target].primary_key:
                raise ValueError("A foreign key must reference the target product's declared primary key.")
        return self


class ProductColumn(ProductModel):
    name: ProductFieldName
    inferred_type: Literal["boolean", "integer", "number", "string", "date", "null", "mixed", "complex", "binary"]
    missing_count: int | None = Field(default=None, ge=0)
    unique_count: int | None = Field(default=None, ge=0)
    protected: bool = False
    source_reference: bool = False


class ProductSample(ProductModel):
    row_number: int = Field(gt=0)
    values: dict[str, str]


class ProductProfile(ProductModel):
    record_count: int | None = Field(default=None, ge=0)
    columns: tuple[ProductColumn, ...] = Field(default=(), max_length=128)
    representative_records: tuple[ProductSample, ...] = Field(default=(), max_length=5)
    geometry_types: tuple[Annotated[str, Field(max_length=32)], ...] = Field(default=(), max_length=14)
    crs: str | None = Field(default=None, max_length=36)
    byte_size: int = Field(ge=0)


class HistoricalProduct(ProductModel):
    name: ProductName
    kind: ProductKind
    file_format: ProductFormat
    relative_path: str
    artifact_id: str
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    primary_key: ProductFields = ()
    profile: ProductProfile


def is_coordinate_field(name: str) -> bool:
    split = re.sub(r"([a-z])([A-Z])", r"\1_\2", name)
    return bool(_COORDINATE.search(split.casefold()) or split.casefold() in {"x", "y", "z"})


def safe_product_input(value: Any) -> Any:
    """Remove coordinate-bearing structures from new multi-product task contexts."""
    if isinstance(value, dict):
        return {name: safe_product_input(item) for name, item in value.items() if not is_coordinate_field(name)}
    if isinstance(value, list):
        return [safe_product_input(item) for item in value]
    if isinstance(value, str) and (_GEOMETRY_TEXT.search(value) or _COORDINATE_TEXT.fullmatch(value)):
        return "[REDACTED]"
    return value


def safe_product_cell(value: str, *, hide_evidence: bool) -> str:
    if _GEOMETRY_TEXT.search(value) or _COORDINATE_TEXT.fullmatch(value):
        return "[REDACTED]"
    value = _URL.sub("", value).strip() if hide_evidence else value
    return redact_text(value)[:120]


def projected_products(
    products: tuple[HistoricalProduct, ...], relationships: tuple[ProductRelationship, ...], *,
    product_fields: frozenset[str] | None = None, hide_evidence: bool = False,
) -> tuple[tuple[HistoricalProduct, ...], tuple[ProductRelationship, ...]]:
    """Reduce named products to the fields eligible for this exposure."""
    result = []
    available = {}
    for product in products:
        columns = tuple(
            column for column in product.profile.columns
            if not column.protected and not is_sensitive_key(column.name) and not is_coordinate_field(column.name)
            and (not hide_evidence or not column.source_reference and not _URL.search(column.name))
            and (product_fields is None or column.name in product_fields or f"{product.name}.{column.name}" in product_fields)
        )
        names = {column.name for column in columns}
        available[product.name] = names
        samples = tuple(ProductSample(
            row_number=sample.row_number,
            values={name: safe_product_cell(value, hide_evidence=hide_evidence)
                    for name, value in sample.values.items() if name in names},
        ) for sample in product.profile.representative_records) if product.kind == "table" and names else ()
        result.append(product.model_copy(update={
            "primary_key": product.primary_key if set(product.primary_key) <= names else (),
            "profile": product.profile.model_copy(update={"columns": columns, "representative_records": samples}),
        }))
    links = tuple(
        link for link in relationships
        if set(link.source_keys) <= available[link.source] and set(link.target_keys) <= available[link.target]
    )
    return tuple(result), links


def _characters(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _bounded_product_context(product: HistoricalProduct, relationship_fields: set[str]) -> dict[str, Any]:
    profile = product.profile.model_dump(
        mode="json", exclude={"columns": {"__all__": {"protected", "source_reference"}}}, exclude_none=True,
    )
    payload = {
        "name": product.name, "kind": product.kind, "file_format": product.file_format,
        "primary_key": list(product.primary_key), "profile": profile,
    }
    columns = profile["columns"]
    samples = profile["representative_records"]
    column_count, record_count = len(columns), len(samples)
    if _characters(payload) <= 3_500:
        return payload
    # Keep schema ahead of samples and prioritize declared keys over other fields.
    rows = tuple(samples)
    samples.clear()
    columns.sort(key=lambda column: (
        column["name"] not in product.primary_key, column["name"] not in relationship_fields,
    ))
    while columns and _characters(payload) > 3_300:
        columns.pop()
    available = {column["name"] for column in columns}
    if not set(product.primary_key) <= available:
        payload["primary_key"] = []
    for row in rows:
        sample = {**row, "values": {key: value for key, value in row["values"].items() if key in available}}
        samples.append(sample)
        if _characters(payload) > 3_350:
            samples.pop()
            break
    if len(columns) < column_count:
        profile["omitted_column_count"] = column_count - len(columns)
    if len(samples) < record_count:
        profile["omitted_representative_record_count"] = record_count - len(samples)
    return payload


def episode_product_context(item: ProjectDemonstration) -> dict[str, Any]:
    """Return bounded profiles and relationships suitable for adaptation or local review."""
    if item.partition.value != "adaptation":
        raise ValueError("Product context requires the adaptation partition.")
    if not item.products:
        return {}
    profiles, relationships = projected_products(item.products, item.relationships)
    relationship_fields: dict[str, set[str]] = {product.name: set() for product in profiles}
    for link in relationships:
        relationship_fields[link.source].update(link.source_keys)
        relationship_fields[link.target].update(link.target_keys)
    products = [_bounded_product_context(product, relationship_fields[product.name]) for product in profiles]
    available = {product["name"]: {column["name"] for column in product["profile"]["columns"]} for product in products}
    visible_links: list[dict[str, Any]] = []
    for link in relationships:
        if set(link.source_keys) <= available[link.source] and set(link.target_keys) <= available[link.target]:
            entry = link.model_dump(mode="json", exclude_none=True)
            if _characters([*visible_links, entry]) <= 3_500:
                visible_links.append(entry)
    omitted = len(relationships) - len(visible_links)
    return {
        "products": products,
        "product_relationships": visible_links,
        **({"omitted_product_relationship_count": omitted} if omitted else {}),
    }
