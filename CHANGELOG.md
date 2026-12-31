# Changelog

## 0.4.0

- Keep the original DonDive theme and add Mac-inspired light, dark and system-following browser themes. Change **Appearance** without changing the selected task, board data, or worker actions. Original local SVG icons, rounded panels and short transitions support the new visual design; reduced-motion settings are respected.
- Persist only allowlisted view options, including appearance, at the same browser origin (including port). Resetting other view settings retains the selected appearance. No task text, project names, search terms or credentials are stored in these preferences.
- Reuse existing task-card nodes when changing selection, avoiding unnecessary list redraws. Build a transaction-local index for larger readiness snapshots without changing claim rules, returned reasons, display limits or the database schema. See the synthetic measurements and their limitations in [Architecture](docs/ARCHITECTURE.md#snapshot-performance-040).
- The application remains a manual local workboard. Theme changes and performance optimizations add no model calls, provider integrations, automated task execution or remote worker controls.

## 0.3.0

- Start in a monochrome **Overview** with real local board totals and recent recorded activity, then open **Workboard**, **Projects**, or **Activity**. Original, self-contained atmospheric SVG artwork and line-art numerals are decorative, not a camera feed, heartbeat, or worker/process indicator. Ready counts marked “loaded” cover only the loaded task list.
- Navigate the local task list with readiness, project, stage and role filters, optional grouping and sorting, and comfortable or compact density. Narrow-screen filters and task details fit a mobile viewport.
- Use keyboard shortcuts for search, navigation, refresh and opening the new-task dialog; single-key shortcuts can be disabled. Fixed view preferences persist at the same local browser origin (including port), can be reset, and do not persist search terms, project names or task contents.
- Inspect an existing local board using the read-only workflow doctor (`hq_doctor.py`). It reports readiness, wait cycles and recovery hints for the entire board or a selected project, in Markdown or JSON. It does not claim work, start workers, repair storage or prove external work happened.
- Improve first-run and troubleshooting guidance, and verify the portable delivery includes Doctor, its dependencies, and both synthetic demos. The application is still local: handoffs are previews for deliberate manual sharing, and there are no provider calls.

## 0.2.1

Compatibility and startup corrections:

- Resolve default board directories to canonical paths, so equivalent Windows and macOS path aliases are handled consistently.
- Bind the numeric loopback dashboard without an unnecessary reverse DNS lookup; retain the existing local-only and exclusive Windows bind behavior.
- Cover path aliases and DNS-independent startup in regression tests; use synthetic fixtures and controlled test deadlines.
- Run the existing read-only CI checks on release-candidate branches before promoting a release.

No new runtime dependencies, model calls, remote access, credentials, or data migration are introduced.

## 0.2.0

Introduced the redesigned local task desk, readiness and atomic next-task claims, circular-wait checks, read-only manual handoff bundles, parallel-work demonstrations, and a reproducible portable ZIP. The application remains a local, manually operated coordination board.
