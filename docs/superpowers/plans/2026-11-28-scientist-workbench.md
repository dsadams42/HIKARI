# Scientist workbench implementation plan

**Goal** Open HIKARI into upload-first onboarding and keep the proposed and approved workflows in a persistent project tab.

**Architecture** Use the loopback Starlette browser handoff. Keep browser job state separate from scientific execution. Reuse initialization, project lifecycle, collection, evidence, review, and export services.

**Spec** [Browser workbench handoff](../../browser_workbench_handoff.md), with the agreed upload, draft-build, clarification, and project-specific controls.

- [x] Verify mixed uploads, paired examples, explicit roles and transfer authorization. Archive originals. Feed bounded downstream passages into both initialization routes.
- [x] Persist background build and run state, reopen by project ID, retain workflow versions, and record clarification and approval through existing services.
- [x] Render the local browser shell, project tabs, package-derived task controls and result fields, evidence review, and export. Wire both launchers to the browser workbench.
- [x] Test valid and malformed uploads, duplicate launches, external-origin rejection, build-to-review on synthetic evidence, and recovery. Check the browser at desktop and narrow widths.

Project tabs render from approved data contracts with ordinary UI components. The repository does not include an OASIS checkout. The integration patterns in the handoff provide the reference for this delivery.

Verification used the full Python suite (577 passed, 11 opt-in integrations skipped),
103 repository checks, and a synthetic HTTP integration test from uploads through a revised
workflow. Edge verified onboarding layout, project approval and reload at desktop and 390px.
The browser extension restricted automated file selection, so upload bytes were exercised
through the live loopback API. Live provider and macOS launcher verification remain separate.
