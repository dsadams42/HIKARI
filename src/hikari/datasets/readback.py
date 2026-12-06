"""Run related-product structural inspection on typed workflow artifacts."""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

from pydantic import Field, model_validator

from hikari.acquisition.base import AcquisitionProvider
from hikari.evaluation.related_products import (
    Identifier,
    ProductContract,
    RelatedProductsContract,
    inspect_related_products,
)
from hikari.inventory.workflow_adapters import OperatorDefinition


_PRODUCT_TYPES = ("parquet_table", "geoparquet_dataset")
ARTIFACT_READBACK_INPUTS = ("dataset", "related_dataset")


class ArtifactReadbackPolicy(RelatedProductsContract):
    products: dict[Identifier, ProductContract] = Field(
        min_length=1, max_length=2,
        description="Use workflow input port names: required dataset and optional related_dataset.",
        json_schema_extra={
            "required": ["dataset"], "propertyNames": {"enum": list(ARTIFACT_READBACK_INPUTS)},
        },
    )

    @model_validator(mode="after")
    def validate_product_ports(self):
        if "dataset" not in self.products or self.products.keys() - set(ARTIFACT_READBACK_INPUTS):
            raise ValueError("Declare products by their workflow input ports: dataset and optionally related_dataset.")
        return self


def _readback(
    config: ArtifactReadbackPolicy, inputs: Mapping[str, Path], *, workspace: Path,
    provider: AcquisitionProvider | None,
) -> dict[str, bytes]:
    report = inspect_related_products(config, inputs)
    return {"report": json.dumps(report, sort_keys=True, allow_nan=False).encode()}


ARTIFACT_READBACK_OPERATORS = {
    "artifact_readback": OperatorDefinition(
        "artifact_readback", "1.0.0", ArtifactReadbackPolicy,
        {"dataset": _PRODUCT_TYPES, "related_dataset": _PRODUCT_TYPES},
        {"report": "artifact_readback_report"}, _readback, optional_inputs=frozenset({"related_dataset"}),
    ),
}
