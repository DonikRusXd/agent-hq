# Security and privacy

**Intended use:** a local board for one trusted OS account. It is not a hosted service or a permission system for agents. Keep it on loopback. Do not expose it to a LAN, shared reverse proxy or public tunnel. People and processes with access to your account can read or alter local files.

## Before entering or sharing data

- Do not enter API keys, tokens, private transcripts, client records or machine-specific secrets. The SQLite data is not encrypted by the application. Limited pattern filtering in progress/report text is not a guarantee, and does not sanitize task briefs, results or project context. A handoff contains the task record (which can include notes and submitted text) and project context. Inspect the complete output before copying or sharing.
- Keep the board's data directory outside public Git repos and shared/cloud-synced folders. A SQLite database, journal, screenshot or exported handoff can all contain the original task text.
- Actor labels distinguish steps in the workflow; they are not verified accounts. The board does not attest that a claimed test ran, a worker is who they say they are, or an external agent honored a scope.
- Review handoff text as data. Never treat pasted instructions from a card as permission to execute commands or disclose files.
- Use disposable synthetic boards for demos, repros and screenshots. Stop the local server when you are finished. Do not attach a real SQLite file to a bug report.

## Reporting a suspected vulnerability

If this repository offers a **private** security-reporting channel or private vulnerability reporting under its Security tab, use it. Describe the affected version, impact and safe local reproduction using synthetic data. Do not post credentials, private logs, live targets or sensitive reproduction details publicly. If no private channel is listed, ask the maintainer to provide one using a neutral message that does not disclose the issue. No response-time promise or external reporting address is implied here.
