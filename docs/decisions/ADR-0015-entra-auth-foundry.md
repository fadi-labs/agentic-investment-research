# ADR-0015: Entra ID authentication to Foundry, no API key

- Status: Accepted (2026-12-07). Merged 2026-12-21 with ADR-0019 (host-only app sign-in, 2026-12-18) and ADR-0020 (how key access is turned off, 2026-12-18). This page is the current decision; the two numbers remain as short pointers.
- Context: The first design used a Foundry API key from an environment variable, and stored the same key in a protected GitHub environment for live evaluations (ADR-0010). A key is a long-lived shared secret. Anyone who holds it can call every deployment on the resource, and it cannot be tied to one caller. Foundry supports Microsoft Entra ID tokens for inference and lets key-based access be turned off. Facts checked 2026-12-07 ([configure Entra ID for Foundry models](https://learn.microsoft.com/azure/foundry/foundry-models/how-to/configure-entra-id)):
  - Inference with Entra ID needs the **Cognitive Services User** role at the scope of the Foundry resource. Owner and Contributor do not grant inference access.
  - The token scope is `https://ai.azure.com/.default`.
  - `disableLocalAuth: true` turns key access off.
  - Microsoft recommends a deterministic credential chain over `DefaultAzureCredential` in production.

## Decision

- **Entra ID only.** The model client gets tokens through a `ChainedTokenCredential` built from the setting `models.auth.credential_chain`, in that order. The default is `[environment, azure_cli]`. The app runs on the host and signs in with `az login`; the `environment` entry is skipped when its variables are not set.
- **No container identity.** No service principal and no certificate are created for the app. Docker Compose runs PostgreSQL and an app image that holds no Azure identity, and mounts no certificate. The environment-only settings for client id, tenant id and certificate path stay, unused by default, so a container identity can be added later without a settings change. Running the app in Docker against Foundry needs a new decision first, which adds that identity back.
- **Least privilege.** The app's identity gets only Cognitive Services User on the Foundry resource. The `infra/foundry/` setup assigns the roles.
- **GitHub live evaluations without a secret.** The `live-evals` workflow signs in with OpenID Connect workload identity federation. Its identity has a federated credential limited to the subject of the protected `live-evals` environment, holds no secret or certificate, and gets Cognitive Services User on the resource and Azure AI User on the project, so it can log results (ADR-0010). Only the client, tenant and subscription ids are stored in GitHub, as variables.
- **Key access off, in two deployments.** Azure refuses to create a Foundry account with `disableLocalAuth: true` (preflight error `715-123420`; a validation with `false` passed), and Azure creates two keys with every account. So the setup creates a new account with key access on, waits until the account reports `Succeeded` (a second operation during a running one gives `RequestConflict`), and turns key access off in a second deployment of the same run. The template takes `disableLocalAuth` as a parameter: `false` for the first deployment of a new account, `true` for every other one, including a rerun that finds an account left on by an interrupted run.
- **No key is read, listed or regenerated.** Once key access is off, no key works, so regeneration adds nothing for a single-user account whose keys were never read. The `check` step fails when `disableLocalAuth` is not `true`, which also covers someone turning it back on.
- **Health check.** `health` acquires a token and reports whether it worked, without printing it (FR-093).

## Alternatives considered

- **API key in `.env` (the original design):** simplest, but it is a shared, long-lived secret, and it must also be copied to GitHub.
- **`DefaultAzureCredential`:** convenient, but it tries many sources in an order that differs between machines.
- **A container service principal with a client certificate (this ADR's first version):** ready for running the app in Docker, but it adds an identity, a certificate and a rotation task that nothing uses, because the maintainer runs the app on the host.
- **Mounting the host's Azure CLI login into the container:** avoids a service principal, but needs the Azure CLI in the image and ties the container to a personal login.
- **Create the account with key access off:** rejected by Azure.
- **Regenerate both keys between the two deployments:** revokes keys that nobody read, adds two `az` calls and tests, and Azure refuses key operations once key access is off, so the order would matter.
- **Turn key access off in the portal by hand:** not repeatable, and the setup exists so that nothing is done by hand.

## Consequences

- No Foundry key is used anywhere: not on the host, in the container or in GitHub. Threats T4 and T12 shrink, and T16 covers only tokens on the host until a container identity is added.
- For the minutes between the two deployments, a new account's keys work. Nobody holds them and the setup does not read them. If the second deployment fails, the account stays on until the next run finds it and turns it off. If key access were ever turned back on, the original keys would work again, which `check` reports as a failure (threat T4 relies on that check).
- Setup has one identity, the GitHub one, and no certificate to renew.
- Role assignments can take up to 5 minutes to propagate. The setup guide says so.

## History

- 2026-12-07: first version, with a container service principal and certificate and key regeneration.
- 2026-12-18, ADR-0019: the container identity was dropped, as above.
- 2026-12-18, ADR-0020: the two-deployment order and the end of key regeneration, as above.
