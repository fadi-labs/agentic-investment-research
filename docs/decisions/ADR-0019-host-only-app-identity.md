# ADR-0019: App signs in with the host's Azure CLI login only; no container identity yet

- Status: Accepted (2026-12-18). Amends ADR-0015.
- Context: ADR-0015 gave the app two ways to sign in to Foundry: `az login` on the host, and a service principal with a client certificate for the app in Docker Compose. The maintainer runs the app on the host, not in Docker. Docker Compose is used for PostgreSQL. A service principal with a certificate that nothing uses would still have to be created, kept outside the repository, rotated and guarded (threat T16). The GitHub `live-evals` workflow still needs its own identity, because it cannot use the maintainer's login.

## Decision

- **The app signs in through the host's Azure CLI login** (`az login`). The default `models.auth.credential_chain` stays `[environment, azure_cli]`. The environment credential is skipped when its variables are not set.
- **No container service principal and no certificate are created.** The `infra/foundry/` setup script does not create them, and Docker Compose mounts no certificate. The environment-only settings for the client id, tenant id and certificate path stay, unused by default, so a container identity can be added later without a settings change.
- **The GitHub live-evaluation identity stays** as ADR-0015 describes. The setup script creates it with an OpenID Connect federated credential limited to the protected `live-evals` environment, and it holds no secret or certificate. It gets Cognitive Services User on the resource and Azure AI User on the project.
- Everything else in ADR-0015 is unchanged: Entra ID only, no API key, key access off, least privilege, `health` acquires a token.

## Alternatives considered

- **Keep the container service principal (ADR-0015 as written):** ready for running the app in Docker, but it adds an identity, a certificate and a rotation task that nothing uses.
- **Create it only when a setting turns it on:** keeps the option in the script, but adds code and tests for a path nobody runs. Adding it later is cheap: one more identity in the setup script.

## Consequences

- Setup has one identity fewer and no certificate to renew. Threat T16 covers only tokens on the host until a container identity is added.
- Running the app inside Docker needs a new decision first, which adds the container identity back.
