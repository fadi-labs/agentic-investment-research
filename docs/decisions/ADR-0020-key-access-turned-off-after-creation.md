# ADR-0020: A new Foundry account is created with key access on and turned off by a second deployment; no key is regenerated

- Status: Accepted (2026-12-18). Amends ADR-0015.
- Context: ADR-0015 says key access is off (`disableLocalAuth: true`) and that keys already issued must be regenerated to revoke them. The first run of the `infra/foundry/` setup against a real subscription showed that Azure rejects creating a Foundry account with `disableLocalAuth: true` (preflight error `715-123420`; `az deployment group validate` passed with `false`). Azure creates two keys with every account, so "no key ever exists" was never true. The app is single-user, and nothing ever read or used those keys.

## Decision

- **A new account is created with key access on, and a second deployment in the same run turns it off.** The setup passes `disableLocalAuth` as a parameter of the template: `false` for the first deployment of a new account, `true` for every other deployment, including a rerun that finds an account left on by an interrupted run.
- **The setup waits until the account reports `Succeeded` before the second deployment.** Azure refuses a second operation on an account while one is running (`RequestConflict`).
- **No key is read, listed or regenerated.** The setup never touches a key. Once key access is off, no key works, so regeneration would add nothing for a single-user account whose keys were never read.
- **Entra ID stays the only way in.** The `check` step fails when `disableLocalAuth` is not `true`, which also covers someone turning key access back on.
- Everything else in ADR-0015 is unchanged: Entra ID only, least privilege, the GitHub live-evaluation identity, `health` acquires a token.

## Alternatives considered

- **Create the account with key access off:** the original design, rejected by Azure.
- **Regenerate both keys between the two deployments:** revokes keys that nobody read. It adds a step, two `az` calls and tests, and Azure refuses key operations once key access is off, so the order would matter.
- **Turn key access off in the portal by hand:** not repeatable, and the setup exists so that nothing is done by hand.

## Consequences

- For the minutes between the two deployments, the new account's keys work. Nobody holds them, and the setup does not read them.
- If key access were ever turned back on, the original keys would work again. `check` reports that as a failure, and threat T4 relies on that check.
- A failed second deployment leaves the account with key access on until the next run, which finds it and turns it off.
