# ADR 0005: Restricted declarative scientific transformations

**Status:** Accepted for HIKARI v0.1  
**Date:** 2026-11-25

## Decision

Represent project-specific transformations and derivations as validated declarative rules interpreted by trusted generalized code. Do not execute generated Python, shell commands, unrestricted expressions, or dynamically installed dependencies during scientific runs.

## Rationale

Scientific computation must be inspectable, reproducible, dimensionally checked where applicable, and attributable to a package rule version. A closed operator set provides addition, subtraction, multiplication, division, ratios, aggregation, conditional calculation, normalization, and unit conversion while preserving derivation lineage.

## Consequences

- Unsupported formulas become visible capability gaps rather than hidden generated software.
- Mathematical validity remains distinct from scientific appropriateness.
- Rule changes require a new package version and remain associated with their original executions.

