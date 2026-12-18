# ADR-0015: Entra ID authentication to Foundry, no API key

- Status: Accepted (2026-12-07). Amended by ADR-0019 (2026-12-18): no container service principal or certificate; the app signs in with `az login` on the host; amended by the Foundry setup (2026-12-18): a new account is created with key access on and turned off in a second deployment, and no key is regenerated.
- Context: The first design used a Foundry API key from an environment variable, and stored the same key in a protected GitHub environment for live evaluations (ADR-0010). A key is a long-lived shared secret. Anyone who holds it can call every deployment on the resource, and it cannot be tied to one caller. Foundry supports Microsoft Entra ID tokens for inference and lets key-based access be turned off. Facts checked 2026-12-07 ([configure Entra ID for Foundry models](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/configure-entra-id)):
  - Inference with Entra ID needs the **Cognitive Services User** role at the scope of the Foundry resource. Owner and Contributor do not grant inference access.
  - The token scope is `https://ai.azure.com/.default`.
  - `disableLocalAuth: true` turns key access off, and no key then works. Azure refuses to create an account with it off, so the setup creates a new account with it on and turns it off in a second deployment, with no key read in between.
  - Microsoft recommends a deterministic credential chain over `DefaultAzureCredential` in production.

## Decision

- **Entra ID by default.** The model client gets tokens through a `ChainedTokenCredential` built from the setting `models.auth.credential_chain`, in that order. The default order is `[environment, azure_cli]`:
  - **On the host during development:** `az login` (Azure CLI credential).
  - **In Docker Compose:** a dedicated service principal with a client certificate. The certificate is mounted read-only, and its path, the client id and the tenant id come from environment variables. No secret value is in YAML or `.env`.
- **Least privilege.** The app's identity gets only Cognitive Services User on the Foundry resource. The live-evaluation identity also gets Azure AI User on the Foundry project, so it can log results (ADR-0010). The `infra/foundry/` setup script assigns these roles.
- **Key access off.** The setup script sets `disableLocalAuth: true` on the Foundry resource (setting `models.auth.disable_local_auth`, default `true`). `models.auth.mode: api_key` remains only as a documented fallback for troubleshooting. It is refused at start-up while `disable_local_auth` is true.
- **GitHub live evaluations without a secret.** The `live-evals` workflow signs in with OpenID Connect workload identity federation. Its federated credential is limited to the subject of the protected `live-evals` environment, and only the client, tenant and subscription ids are stored, as variables.
- **Health check.** `health` acquires a token and reports whether it worked, without printing it (FR-093).

## Alternatives considered

- **API key in `.env` (the original design):** simplest, but it is a shared, long-lived secret, and it must also be copied to GitHub.
- **`DefaultAzureCredential`:** convenient, but it tries many sources in an order that differs between machines. Microsoft advises a fixed chain in production.
- **Mounting the host's Azure CLI login into the container:** avoids a service principal, but needs the Azure CLI in the image and ties the container to a personal login.

## Consequences

- No Foundry key exists anywhere: not on the host, in the container or in GitHub. Threats T4 and T12 shrink, and T16 covers the certificate.
- Setup gains one step: create the service principal and certificate, and the federated credential for GitHub. The setup guide and `infra/foundry/` script document it.
- Role assignments can take up to 5 minutes to propagate. The setup guide says so.
