# ADR-0020: A new Foundry account is created with key access on and turned off by a second deployment; no key is regenerated

- Status: Accepted (2026-12-18). Merged into [ADR-0015](ADR-0015-entra-auth-foundry.md) on 2026-12-21; read that page for the current decision.
- Summary: Azure rejects creating a Foundry account with `disableLocalAuth: true`, so the setup creates it with key access on and a second deployment in the same run turns it off, after waiting for the account to report `Succeeded`. No key is read, listed or regenerated. The `check` step fails if key access is on.
