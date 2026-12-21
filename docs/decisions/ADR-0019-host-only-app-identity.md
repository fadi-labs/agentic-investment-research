# ADR-0019: App signs in with the host's Azure CLI login only; no container identity yet

- Status: Accepted (2026-12-18). Merged into [ADR-0015](ADR-0015-entra-auth-foundry.md) on 2026-12-21; read that page for the current decision.
- Summary: The app runs on the host and signs in with `az login`. No container service principal or certificate is created, and Docker Compose mounts none. The GitHub `live-evals` identity stays, with its OpenID Connect federated credential. Running the app in Docker against Foundry needs a new decision first.
