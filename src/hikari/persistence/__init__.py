"""Shared transactional persistence primitives for HIKARI."""

from hikari.persistence.database import Database
from hikari.persistence.repository import ScientificRepository

__all__ = ["Database", "ScientificRepository"]
