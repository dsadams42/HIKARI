"""Runtime adapters for versioned scientific artifact workflows."""

from types import MappingProxyType

from hikari.datasets.access import DATASET_ACCESS_OPERATORS
from hikari.datasets.aggregation import SCIENTIFIC_AGGREGATION_OPERATORS
from hikari.datasets.comparison import DATASET_COMPARISON_OPERATORS
from hikari.datasets.construction import GEOGRAPHIC_CONSTRUCTION_OPERATORS
from hikari.datasets.fitness import DATASET_FITNESS_OPERATORS
from hikari.datasets.geographic_preparation import GEOGRAPHIC_PREPARATION_OPERATORS
from hikari.datasets.geographic_reference import GEOGRAPHIC_REFERENCE_OPERATORS
from hikari.datasets.harmonization import DATASET_HARMONIZATION_OPERATORS
from hikari.datasets.parquet import PARQUET_OPERATORS
from hikari.datasets.profile import DATASET_PROFILE_OPERATORS
from hikari.datasets.raster import RASTER_OPERATORS
from hikari.datasets.readback import ARTIFACT_READBACK_OPERATORS
from hikari.datasets.record_assembly import SCIENTIFIC_RECORD_ASSEMBLY_OPERATORS
from hikari.datasets.sampling import SAMPLING_OPERATORS
from hikari.datasets.semantics import DATASET_SEMANTIC_OPERATORS
from hikari.datasets.uncertainty import UNCERTAINTY_OPERATORS
from hikari.datasets.vector import VECTOR_OPERATORS
from hikari.evidence.scientific_assessment_adapters import (
    SCIENTIFIC_ASSESSMENT_OPERATORS,
)
from hikari.evidence.workflow_adapters import DOCUMENT_OPERATORS
from hikari.inventory.workflow_adapters import INVENTORY_OPERATORS

ARTIFACT_OPERATORS = MappingProxyType({
    **INVENTORY_OPERATORS,
    **DATASET_PROFILE_OPERATORS,
    **PARQUET_OPERATORS,
    **GEOGRAPHIC_CONSTRUCTION_OPERATORS,
    **GEOGRAPHIC_PREPARATION_OPERATORS,
    **GEOGRAPHIC_REFERENCE_OPERATORS,
    **ARTIFACT_READBACK_OPERATORS,
    **SCIENTIFIC_RECORD_ASSEMBLY_OPERATORS,
    **DATASET_ACCESS_OPERATORS,
    **DATASET_COMPARISON_OPERATORS,
    **DATASET_FITNESS_OPERATORS,
    **DATASET_HARMONIZATION_OPERATORS,
    **DATASET_SEMANTIC_OPERATORS,
    **SCIENTIFIC_AGGREGATION_OPERATORS,
    **SCIENTIFIC_ASSESSMENT_OPERATORS,
    **DOCUMENT_OPERATORS,
    **VECTOR_OPERATORS,
    **RASTER_OPERATORS,
    **SAMPLING_OPERATORS,
    **UNCERTAINTY_OPERATORS,
})
