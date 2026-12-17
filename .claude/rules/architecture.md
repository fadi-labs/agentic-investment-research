# Architecture

- `domain` imports no other layer. Package layout and dependency rule: `docs/architecture/context.md`.
- Decisions live in `docs/decisions/`. Check them before changing structure, storage, dependencies or model access.
- IMPORTANT: if a request contradicts an accepted ADR, YOU MUST stop before editing, name the ADR and ask.
- Breaking changes and decisions that are costly to reverse need a new ADR.
- `interfaces/composition.py` only builds objects, runs start-up checks and calls a use case. Decisions, sequencing and error handling belong in `application`, which receives ports.
- A section of a command that can fail on its own has its own failure boundary: it says that it failed and never hides another section's result.
- Decide a business rule in one function; current and simulated evaluation both call it.
- List a fixed set of names (such as providers) once and derive the rest from it.
- Modules share code through public names, never another module's `_private` ones, and have no import cycles.
- Renderers return lines or print them; never capture stdout to reuse a renderer's output.
