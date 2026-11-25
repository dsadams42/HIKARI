# HIKARI Project Initialization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Create HIKARI's independent repository, authoritative identity documentation, original SVG brand system, responsive static landing page, and verified preview assets.

**Architecture:** A buildless documentation project uses Markdown, HTML, CSS, and SVG only. One PowerShell verification suite checks the artifact contract, while browser and image rendering provide visual QA.

**Tech Stack:** Markdown, semantic HTML5, CSS3, SVG 1.1-compatible XML, PowerShell, Git.

**Spec:** `docs/superpowers/specs/2026-11-25-project-initialization-design.md`

## Global Constraints

- Preserve the exact official name and tagline supplied by the project brief.
- Use no external fonts, scripts, images, or runtime dependencies.
- Do not implement or imply operational framework capabilities.
- Do not publish, create a remote, select a license, or imply institutional approval.
- Keep all work inside `C:\Users\doped\light\HIKARI`.

## Review Focus

- Direct `file://` viewing must resolve every stylesheet, icon, and image reference locally.
- SVG assets must be valid XML, visually distinct on their intended backgrounds, and legible in monochrome.
- The responsive layout must avoid horizontal overflow at desktop and narrow mobile widths.
- The copy must consistently distinguish intended research capabilities from implemented or validated results.
- Every requested identity section and project-information attribute must be present and readable.

---

### Task 1: Artifact contract and foundational documentation

**Files:**
- Create: `tests/verify-project.ps1`
- Create: `README.md`
- Create: `AGENTS.md`
- Create: `.gitignore`
- Create: `docs/project_identity.md`
- Create: `docs/development_log.md`

**Interfaces:**
- Consumes: The approved initialization design and user brief.
- Produces: Canonical identity copy and a verification command used by all later tasks.

- [ ] Write the verifier with independent assertions for required files, identity strings, document sections, parseable XML/HTML, local references, and prohibited capability claims.
- [ ] Run `powershell -NoProfile -ExecutionPolicy Bypass -File tests/verify-project.ps1` and confirm it fails because deliverables do not yet exist.
- [ ] Write the foundational documentation and project instructions.
- [ ] Run the verifier and confirm only later branding/page requirements remain.
- [ ] Commit the artifact contract and foundational documentation.

### Task 2: Original vector brand system

**Files:**
- Create: `assets/branding/hikari-emblem.svg`
- Create: `assets/branding/hikari-logo-light.svg`
- Create: `assets/branding/hikari-logo-dark.svg`
- Create: `assets/branding/hikari-wordmark.svg`

**Interfaces:**
- Consumes: Palette, identity language, and visual principles from `docs/project_identity.md`.
- Produces: Four local SVG assets referenced by the README and landing page.

- [ ] Create the emblem and logo variants with a vertical hexagon, central H, six symmetric circuit extensions, terminal nodes, and system-font wordmark.
- [ ] Run the verifier and confirm all SVG documents parse and required semantic markers are present.
- [ ] Commit the vector brand system.

### Task 3: Static project landing page

**Files:**
- Create: `docs/index.html`
- Create: `docs/styles.css`
- Create: `docs/assets/architecture-concept.svg`

**Interfaces:**
- Consumes: Canonical identity copy and branding assets.
- Produces: A dependency-free responsive article page viewable directly in a browser.

- [ ] Build the semantic article, splash, status treatment, infobox, all ten requested sections, and conceptual architecture illustration.
- [ ] Add responsive, print, reduced-motion, keyboard-focus, and high-contrast-friendly styling.
- [ ] Run the verifier and confirm the complete artifact contract passes.
- [ ] Commit the static landing page.

### Task 4: Visual QA, previews, and repository baseline

**Files:**
- Create: `assets/branding/previews/*.png`
- Modify: `docs/development_log.md`

**Interfaces:**
- Consumes: Completed SVG and HTML/CSS assets.
- Produces: Browser-tested layout, convenient PNG previews, and an auditable initial Git snapshot.

- [ ] Serve the project locally, verify HTTP success, and inspect desktop and mobile browser renders.
- [ ] Render practical PNG previews from the SVG masters and inspect them visually.
- [ ] Run the full verifier again, inspect `git status`, and commit the initialized project without adding a remote.

