# Contract: recording match after a framework update

This is the decision the phase file asks this spec to settle. It changes `docs/architecture/recordings.md` (model requests only) and `infrastructure/replay/recordings.py`.

## Rule

1. A model recording keeps the whole body in `request.json`.
2. The match is on `deployment` and the body **without** the fields in `FRAMEWORK_OWNED_FIELDS`. The same removal is applied to the recorded body when the folder is loaded and to the incoming body when a call is matched, so a recording that still holds such a field matches too.
3. `FRAMEWORK_OWNED_FIELDS` is one tuple in `infrastructure/models/request_shape.py`, each name with a comment saying why it carries no meaning for the answer. It is filled from the spike (research R1). Expected candidates are metadata the framework adds for its own telemetry; none that changes the answer (model, input, instructions, tools, schema, limits, `store`, reasoning) may be listed. A test fails if one of those names is added to the list.
4. The fingerprint in errors is computed on the form without the listed fields, so it is stable across a harmless framework update.
5. A body with a field that is neither expected nor listed fails as `NoRecording`. The message adds the **names** of the top-level fields that no recording of that deployment has, and never a value.

## Request shape check

`test_model_client.py` builds the body for five representative calls through the real framework code on the replay client:

1. plain text
2. declaration-only tools
3. a strict schema
4. a reasoning effort and a limit
5. tools and schema together

For each it asserts only what the app controls: `model`, `input` content, `instructions` content, the tools and schema as given with `strict: true`, `store: false`, `max_output_tokens`, `reasoning.effort`, no `previous_response_id`, no `conversation`, no `stream`. It also asserts the full set of top-level field names equals an expected tuple, so a framework update that adds a field fails here first, with a one-line diff of names.

## After a framework update

1. Run the tests. If only the shape check's field-name assertion fails, read the new name.
2. A harmless framework-owned field: add it to `FRAMEWORK_OWNED_FIELDS` with its comment, and to the expected names. No recording changes.
3. A field that changes the answer or the privacy position: fix the client, then update the affected recordings by hand.
4. The framework version stays pinned in `uv.lock` until this passes.

## Documentation

`recordings.md` gets a short subsection under "Matching": the model-only removal, where the list lives, and the shape check. `test-strategy.md` gets one line in the replay-client paragraph.
