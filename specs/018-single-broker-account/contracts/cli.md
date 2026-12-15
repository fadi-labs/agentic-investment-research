# CLI contract: One-broker, one-account settings

The existing settings error contract remains in effect: invalid settings produce no normal output, print `Invalid settings:` diagnostics to standard error, and exit non-zero. The source file and setting key identify the setting; values are never printed.

Representative diagnostics:

```text
Invalid settings:
- config/local/brokers.yaml: enabled: must have exactly one broker
- config/local/portfolio.yaml: accounts: must have exactly one account
- config/local/portfolio.yaml: accounts: must use the enabled broker (config/local/brokers.yaml)
```

The examples may appear individually or with other independent settings errors. They must not include the configured broker identifier, account ID or label, account number, or account hash.

`--help` remains available when settings are invalid because help-only invocations do not load settings. For a valid configuration, command output is unchanged.
