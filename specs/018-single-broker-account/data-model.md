# Data model: Enforce one broker and one account

This slice adds no entity, stored field, table, or migration. It adds validation rules to the existing effective settings model.

| Canonical field | Settings path | Validation rule | Failure reason |
| --- | --- | --- | --- |
| `BrokersSettings.enabled` | `brokers.enabled` | Exactly one broker entry | `must have exactly one broker` |
| `PortfolioSettings.accounts` | `portfolio.accounts` | Exactly one account entry | `must have exactly one account` |
| `AccountSettings.broker` | `portfolio.accounts[0].broker` compared with `brokers.enabled` | Must equal the one enabled broker | `must use the enabled broker` |

The settings loader reports the source file and setting key using its existing error format. These errors must not include configured broker identifiers, account IDs or labels, account numbers, or account hashes.

The general `Account`, broker mapping, transaction, snapshot, and persistence models remain unchanged. The configured account is still mapped to its stored account by broker as described in `docs/architecture/domain-model.md`.
