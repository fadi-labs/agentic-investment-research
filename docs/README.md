# Agentic Investment Research: documentation

This is the **single product BRD** for the whole agreed scope: core Phases 1 to 5 in detail and optional extensions at outline level. It was produced in Phase 0 (product definition) and agreed on 2026-12-04.

How it is used with the coding assistant:

- **BRD (this folder)** says *what* and *why*: requirements with ids, policy, scope, decisions. It changes rarely and only by decision.
- **Phase files** (`docs/phases/phase-XX-<name>.md`) split one phase into slices. The coding assistant writes each file from the BRD and the phase brief in [roadmap.md](roadmap.md), and the maintainer approves it.
- **Slice specs** (`specs/<number>-<name>/`) hold the spec, plan and tasks for one slice, written with spec-kit and approved by the maintainer before implementation.
- **CLAUDE.md files** hold standing rules for the assistant (repo-wide now; agent folders get their own in Phases 3 and 4, only where they need specific rules).

This folder is for design and development. To install, configure and use the app, start with the [README](../README.md) and the guides in [guide/](guide/).

Read in this order.

| Document | What it settles |
| --- | --- |
| [brd/01-product-vision.md](brd/01-product-vision.md) | Problem, goals, user, journeys, scope, success criteria |
| [brd/02-investment-policy.md](brd/02-investment-policy.md) | Horizons, limits, flags, recommendation categories, abstention |
| [brd/03-functional-requirements.md](brd/03-functional-requirements.md) | Numbered functional requirements (FR-xxx) |
| [brd/04-non-functional-requirements.md](brd/04-non-functional-requirements.md) | Cost, privacy, reliability, observability, quality (NFR-xxx) |
| [brd/05-data-sources.md](brd/05-data-sources.md) | Free data-provider shortlist and replacement strategy |
| [brd/06-model-selection.md](brd/06-model-selection.md) | Model per agent and the 50 DKK/month budget |
| [brd/07-broker-import.md](brd/07-broker-import.md) | Canonical import model, broker mapping files, getting exports in, Nordnet as the first mapping |
| [brd/08-configuration.md](brd/08-configuration.md) | Settings catalogue, defaults, profiles and precedence |
| [../config/README.md](../config/README.md) | Practical reference for configuration files, settings and checked-in defaults |
| [brd/09-data-sent-to-models.md](brd/09-data-sent-to-models.md) | What portfolio data the model may and may not see, and where it runs |
| [brd/decision-log.md](brd/decision-log.md) | All product decisions in one table |
| [architecture/context.md](architecture/context.md) | Components, runtime, repository structure |
| [architecture/domain-model.md](architecture/domain-model.md) | Entities and value objects |
| [architecture/agents.md](architecture/agents.md) | The 4-agent pipeline and its contracts |
| [architecture/test-strategy.md](architecture/test-strategy.md) | Test layers, CI vs manual, the golden set and recorded-response evaluations, the end-to-end workflow test |
| [architecture/recordings.md](architecture/recordings.md) | The format of recorded provider and model responses for replay |
| [architecture/threat-model.md](architecture/threat-model.md) | Threats and mitigations |
| [decisions/](decisions/) | Architecture decision records (ADR-0001 to ADR-0023) |
| [roadmap.md](roadmap.md) | Roadmap with a brief per phase (scope, FRs, acceptance criteria, non-goals) for Phases 1 to 5 and outlines for the optional extensions |
| [phases/phase-00-product-definition.md](phases/phase-00-product-definition.md) | Phase 0 completion record |

The step-by-step loop from phase to merged pull request is in [development-workflow.md](development-workflow.md).

Engineering principles, the AI coding-assistant protocol, git conventions and the definition of done are in [engineering-principles.md](engineering-principles.md).
