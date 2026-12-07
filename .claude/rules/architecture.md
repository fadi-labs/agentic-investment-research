# Architecture

- `domain` imports no other layer. Package layout and dependency rule: `docs/architecture/context.md`.
- Decisions live in `docs/decisions/`. Check them before changing structure, storage, dependencies or model access.
- IMPORTANT: if a request contradicts an accepted ADR, YOU MUST stop before editing, name the ADR and ask.
- Breaking changes and decisions that are costly to reverse need a new ADR.
