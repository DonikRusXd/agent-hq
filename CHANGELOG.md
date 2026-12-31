# Changelog

## 0.2.1

Compatibility and startup corrections:

- Resolve default board directories to canonical paths, so equivalent Windows and macOS path aliases are handled consistently.
- Bind the numeric loopback dashboard without an unnecessary reverse DNS lookup; retain the existing local-only and exclusive Windows bind behavior.
- Cover path aliases and DNS-independent startup in regression tests; use synthetic fixtures and controlled test deadlines.
- Run the existing read-only CI checks on release-candidate branches before promoting a release.

No new runtime dependencies, model calls, remote access, credentials, or data migration are introduced.

## 0.2.0

Introduced the redesigned local task desk, readiness and atomic next-task claims, circular-wait checks, read-only manual handoff bundles, parallel-work demonstrations, and a reproducible portable ZIP. The application remains a local, manually operated coordination board.
