"""Persistent, bounded multi-round scientific collection."""

from hikari.collection.models import (
    CollectionBudget,
    CollectionRound,
    CollectionRun,
    CollectionRunState,
    CollectionStrategy,
)
from hikari.collection.store import CollectionStore


def __getattr__(name: str):
    if name == "CollectionCoordinator":
        from hikari.collection.service import CollectionCoordinator

        return CollectionCoordinator
    raise AttributeError(name)

__all__ = [
    "CollectionBudget",
    "CollectionCoordinator",
    "CollectionRound",
    "CollectionRun",
    "CollectionRunState",
    "CollectionStrategy",
    "CollectionStore",
]
