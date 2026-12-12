# Research: SkillSpector CI Security Check

## 1. Pinning and installation

**Decision**: Install SkillSpector from upstream commit `9af01233e8f77a83c230829787e243e56d5c24e7` (release v2.13.9) in a dedicated development dependency group, with resolved dependencies recorded in `uv.lock`.

**Rationale**: The release tag currently resolves to that commit, and the upstream project is Apache-2.0 licensed. The PyPI URL for version 2.13.9 returned 404 during research, so use the Git source rather than assume a package release. A commit pin is more stable than the mutable release tag. The project already uses `uv` and a lockfile; a dedicated group keeps the scanner out of runtime dependencies and the default application environment.

**Source**: [v2.13.9 release](https://github.com/NVIDIA/SkillSpector/releases/tag/v2.13.9), [tag ref](https://api.github.com/repos/NVIDIA/SkillSpector/git/ref/tags/v2.13.9), [pyproject.toml at pinned commit](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/pyproject.toml), [LICENSE at pinned commit](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/LICENSE).

## 2. Static scan and data egress

**Decision**: Scan the local collection recursively with `--no-llm` and report incomplete scans. Do not configure a provider or API key; findings and scanner failures are advisory and do not gate CI.

**Rationale**: Upstream documents `--recursive` for collections and `--no-llm` for static-only analysis. It never executes scanned skills. SC4 still performs free, unauthenticated OSV.dev lookups for dependency names and versions by default, even with LLM analysis disabled. It does not send complete skill files to OSV. This is the narrow exception accepted in ADR-0009, NFR-050, and the test strategy; tests and provider/model calls stay network-free. The initial scan surfaced three HIGH hits in documentation-only ignore patterns and incomplete parser/reference analysis across several skills. The maintainer approved summary-only suppression for those three exact fingerprints, with a recorded reason; the raw artifact and all other findings remain visible.

**Sources**: [README: recursive collections and static analysis](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/README.md), [README: OSV and data egress](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/README.md#trust-model-and-data-egress), [SC4 design](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/docs/SC4-osv-live-vulnerability-lookups.md).

## 3. Reporting and exit status

**Decision**: Parse the JSON report and scanner exit status with a small repository helper that writes a concise summary, applies only the three reviewed exact-fingerprint suppressions, preserves the raw report, and never gates the overall CI result.

**Rationale**: SkillSpector's CLI may return nonzero for findings or incomplete analysis. Those outcomes are useful scan signals but must not block merges. Recursive JSON reports expose per-skill assessments and top-level `execution_successful` and `analysis_completeness`, allowing the helper to distinguish findings, incomplete coverage, and scanner errors in its summary. The CI job remains non-blocking even if the scanner or summarizer fails.

**Sources**: [CLI exit handling and recursive JSON report](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/src/skillspector/cli.py), [README: report fields and risk scoring](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/README.md#risk-scoring), [suppression format](https://github.com/NVIDIA/SkillSpector/blob/9af01233e8f77a83c230829787e243e56d5c24e7/docs/SUPPRESSION.md).

## 4. Alternatives considered

- **Use the CLI exit code as a CI gate**: rejected because any scan findings or incomplete analysis would block CI, contrary to the advisory requirement.
- **Skip summaries and retain only the CLI output**: rejected because maintainers need a concise, durable view of findings and coverage in the CI run.
- **Enable LLM analysis**: rejected because it would transmit skill contents to a provider, require credentials, add cost, and make findings less deterministic.
- **Install from an unpinned tag or floating branch**: rejected because scanner behavior could change without a repository update.
- **Add SkillSpector to runtime dependencies**: rejected because it is a maintainer/CI tool, not application functionality.
