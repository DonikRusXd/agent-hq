# Roadmap

This document distinguishes features in the shipped source from ideas for future contributors. It is not a release schedule or a record of external adoption.

## In this release

- Local SQLite coordination: task cards, roles, dependencies, scoped claims, blocking, progress and explicit review.
- CLI allocation of ready work and machine-readable reasons when a task cannot be claimed, plus the corresponding local-board visibility.
- Manual handoffs and deliberately exported [task bundles](BUNDLES.md). Agent HQ does not contact a provider, execute an external action or supervise editors.
- Offline review and parallel-release examples that run against the core, with a local acceptance check.
- A documented [local release-package workflow](PACKAGING.md).

## Candidate improvements (not shipped here)

| Candidate | Why it may help | Evidence before marking shipped |
| --- | --- | --- |
| Accessible readiness and review states | Better keyboard navigation, visible focus and error descriptions. | Browser and screen-reader checks against reproducible workflows. |
| More platform coverage | Identify Python or filesystem behavior that differs across OS releases. | Actual CI or local logs from the named platforms; no promise based on one Windows run. |
| Better manual handoff documentation | Reduce context-copy mistakes without connecting accounts. | Reproducible task or fixture, privacy review and a reader who can use the guide. |
| Recovery and workflow diagnostics | Make a stalled board easier to understand without destructive defaults. | Synthetic regression tests, documented recovery behavior, no accidental state changes. |

Deliberately out of scope unless the trust design changes: unattended model execution, chat-history scanning, credentials, remote control, multi-tenant authentication and quota brokering.

A useful roadmap contribution is a tested, documented improvement tied to an actual reported problem. An open issue is not evidence of a shipped feature; a local demo is not evidence of production usage.
