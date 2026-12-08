# ADR-0017: Global Standard model deployments by default

- Status: Accepted (2026-12-08). Amends ADR-0002: the Foundry resource stays in an EU region, but inference may run outside the EU.
- Context: The first design required EU Data Zone deployments. The prices and cost estimate in brd/06 are for Global Standard, and EU Data Zone usually costs somewhat more. Prompts contain no identity, quantities or amounts in currency (brd/09). Facts checked 2026-12-08 ([data privacy](https://learn.microsoft.com/en-us/azure/foundry/responsible-ai/openai/data-privacy), [deployment types](https://learn.microsoft.com/en-us/azure/foundry/foundry-models/concepts/deployment-types)):
  - Global deployments may process prompts and responses in any Azure region where the model is deployed. Data Zone deployments of a resource in an EU country process them within the EU data zone.
  - For both types, data at rest, including the abuse-monitoring store, stays in the geography of the Foundry resource.
  - Prompts and completions are not used to train the base models, whatever the deployment type.
  - Abuse-monitoring reviewers are in the EEA for models deployed in the EEA. Microsoft does not say whether that covers Global deployments.
- Decision: The setting `models.deployment_type` accepts `global_standard` (default, Azure SKU `GlobalStandard`) and `eu_data_zone` (SKU `DataZoneStandard`). It replaces `models.endpoint_region`. It applies to every deployment, including the judge. The Foundry resource stays in an EU region (`models.resource_region`).
- Alternatives considered:
  - **EU Data Zone only (the original design):** keeps processing in the EU, but costs more.
  - **Global Standard only:** simpler, but returning to EU processing would need a code change.
- Consequences:
  - Holdings with their weights, gain/loss % and purchase price per share may be processed outside the EU. The allowlist in brd/09 is unchanged, and `privacy.share_with_models` can narrow it.
  - The default token prices match the default deployment type. Anyone who switches to `eu_data_zone` must also update `models.prices_per_million_tokens`, or tracked cost is too low.
  - The setting describes the expected deployment, which the `infra/foundry/` setup applies (FR-099). Changing it has no effect until the setup is run again.
