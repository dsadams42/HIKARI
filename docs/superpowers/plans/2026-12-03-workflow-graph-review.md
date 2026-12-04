# Workflow graph review implementation plan

**Goal** Give scientists a single project setup path, a dependency graph they can review directly, and a live view of approved workflow execution.

**Architecture** Keep the loopback Browser Workbench, current compiler, and approval lifecycle. Add structured connection references to the existing workflow feedback service. Generate Mermaid from validated HIKARI graph data and attach controls to the rendered graph. Keep workload repetition under the collection controller.

- [x] Add node and edge feedback, graph-level comments for missing steps, and a proposed complete-row collection change. Reject stale or invalid selections and retain explicit application and approval.
- [x] Render proposal, compiled, and runtime graphs with local Mermaid. Verify edge and node selection, readable state and keyboard controls, and bounded repeat indicators.
- [x] Consolidate guided project navigation and expose run history within Workflows. Preserve artifact workflows and archived run history.
- [x] Exercise synthetic feedback and status changes. Inspect rendered desktop and narrow views and document operator behavior.
