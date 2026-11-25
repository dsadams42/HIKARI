# HIKARI Project Initialization Design

## Intent

Establish HIKARI as an independent scientific research project with a durable written identity, an original geometric visual system, and a polished local-only introductory website. The result should be credible in a national-laboratory, publication, presentation, and open-source context while making no claim that the future framework already exists.

## Goals

- Preserve the supplied name, acronym, tagline, description, principles, and relationship to OASIS.
- Create original, dependency-free SVG branding in light and dark variants.
- Create a responsive, Wikipedia-like static landing page that separates intended capabilities from demonstrated status.
- Initialize an independent local Git repository and verify the deliverables.

## Non-goals and anti-goals

- No agent orchestration, reasoning integration, crawler, evidence model, adaptation mechanism, scientific evaluation framework, project workflow, or local-model infrastructure.
- No remote publication, public repository, software license, institutional endorsement, or experimental-result claim.
- No copyrighted franchise imagery or visual imitation; the fictional reference remains a brief etymological note.

## Approach

Use semantic HTML and a local CSS file for a buildless, directly viewable landing page. Construct the emblem and logo family as hand-authored SVG using only geometric primitives, paths, and system-font fallbacks. Keep project identity in `docs/project_identity.md`, with the README and landing page derived from that reference. Verify file presence, XML/HTML parseability, local asset references, required identity strings, responsive CSS, and prohibited implementation claims through a PowerShell test script; render and inspect browser screenshots and PNG previews for visual QA.

## Alternatives considered

- A framework-based frontend was rejected because it adds dependencies and implies an application architecture outside this session.
- Raster-first branding was rejected because the requested master assets must remain editable and scalable.
- A documentation-generator site was rejected because direct browser viewing without a server or build step is a core requirement.

## Constraints

The palette is fixed to cyan `#38BDF8`, deep midnight `#0B1120`, dark slate `#1E293B`, muted slate `#64748B`, light neutral `#F8FAFC`, and white `#FFFFFF`. The page must work from `file://`, use no external dependencies, remain responsive, and clearly label architecture as preliminary and conceptual.

