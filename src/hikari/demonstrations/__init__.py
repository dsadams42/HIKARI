"""Scientist-friendly historical demonstration ingestion and profiling."""

from hikari.demonstrations.ingestion import ingest_collection
from hikari.demonstrations.models import DemonstrationCollection, ProjectDemonstration

__all__ = ["DemonstrationCollection", "ProjectDemonstration", "ingest_collection"]
