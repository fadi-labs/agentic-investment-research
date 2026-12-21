# ADR-0012: Foundry guardrails on every model deployment

- Status: Accepted (2026-12-05); amended by ADR-0018 (no digest or alerts; blocked items are listed in the report)
- Context: Agents read news, filings and announcements written by third parties; any of them can contain text that tries to steer the model (indirect prompt injection). The app already treats retrieved content as untrusted evidence, gives agents read-only tools and validates every output (threat T3). Microsoft Foundry adds a platform layer: guardrails (content filters and Prompt Shields) on each model deployment. Facts checked 2026-12-04:
  - Every model deployment gets Microsoft's default guardrail (Microsoft.DefaultV2). Jailbreak (user prompt attack) detection is on by default; **document (indirect) attack detection is off by default** and must be enabled.
  - Document attack detection only checks content that the prompt marks as documents (document delimiters, JSON-escaped content).
  - On model deployments, guardrails check **user input and output**. Tool-call and tool-response checks exist only for agents running inside Foundry Agent Service (preview); this product's agents run locally with Microsoft Agent Framework.
  - A blocked prompt returns HTTP 400 with code `content_filter`; a filtered completion returns `finish_reason: content_filter`; annotations are returned with the response.
  - Prompt Shields are trained mainly on English content; behaviour on Danish text must be tested.
  - Spotlighting (base-64 encoding of documents) is in preview, adds tokens and can make the model mention the encoding.
  - Sources: [guardrails overview](https://learn.microsoft.com/en-my/Azure/foundry/guardrails/guardrails-overview), [Prompt Shields](https://learn.microsoft.com/azure/ai-services/openai/concepts/content-filter-prompt-shields), [document marking](https://learn.microsoft.com/en-gb/azure/ai-foundry/openai/concepts/content-filter-document-embedding), [content filtering responses](https://learn.microsoft.com/en-us/azure/foundry-classic/foundry-models/concepts/content-filter).

## Decision

- Every Foundry deployment used by the agents and the judge is assigned a **custom guardrail** based on Microsoft.DefaultV2 (setting `guardrails.guardrail_name`):
  - content filters (hate, sexual, violence, self-harm) at **medium** on input and output;
  - **user prompt attack** detection: block;
  - **document attack** detection: **on, block**;
  - spotlighting: off by default (setting), revisited when it leaves preview;
  - other default controls unchanged.
- The Foundry setup in `infra/foundry/` (a Bicep template with an az CLI wrapper, FR-099) creates the guardrail and assigns it to each deployment; the setup guide documents the same steps for the portal.
- The app passes news, filings and announcements as **marked, escaped documents** (FR-047), so document attack detection applies to them.
- **Block handling** (FR-048, settings in `guardrails.yaml`):
  - **Blocked input:** the item is skipped for this run, no retry. It is logged with item id, source links and guardrail categories, never the content. The report lists it under "Blocked by safety filter" with its deterministic facts (rule, price move, filing type) and source links, so the user can read it (ADR-0018: there is no digest).
  - **Filtered output:** the item ends as "Insufficient evidence" with the reason "safety filter".
  - A blocked or filtered item never sends an immediate alert on its own.
  - The outcome is recorded on `AgentCall` (`safety_outcome`, `safety_categories`).
- Guardrail behaviour is tested: recorded blocks in layer-1 replays and end-to-end scenario 6 (free); planted document attacks and normal Danish and English announcements in the live golden set (ADR-0010).

## Alternatives considered

- **Rely on app-level controls only:** cheaper to reason about, but misses a free, maintained platform layer and its annotations.
- **Annotate only, never block:** keeps every item flowing, but lets a detected attack reach the model; rejected for document attacks.
- **Retry without the flagged document:** the block does not say which document triggered it; retrying item by item adds cost and complexity for little gain while the deterministic facts are still shown.

## Consequences

- An attacker can at most suppress the agent explanation for one item; the facts and links still reach the user (threat T14).
- False positives on Danish announcements would hide explanations; the live golden set measures this before release.
- Guardrails sit on the deployment, outside the code: the setup script and its documented settings are the source of truth.
- Tool-call and tool-response checks, custom domain guardrails, safety evaluators and red teaming stay in extension E7; human review in Foundry is out of scope (roadmap, Out of scope: future options).
