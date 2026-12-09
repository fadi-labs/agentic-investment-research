---
name: slice-phase
description: Split a roadmap phase or extension into small slices, each ready for /speckit-specify. Use when starting a new phase or when asked to break a phase into specs.
argument-hint: "<phase number or extension, e.g. 1 or E2>"
---

Split phase `$ARGUMENTS` into slices. Plan only: write no code and no specs. If no phase was given, ask which one.

## Read

1. The phase's row and brief in `docs/roadmap.md`.
2. The BRD text of every FR the phase lists, and the NFRs, ADRs and architecture docs it touches.
3. The existing code and the previous phase file, including its open items.

If the roadmap table and the brief list different FRs, use both and report the difference. If the previous phase is not complete, say so before continuing.

## Slice

Each slice:

- delivers one working result that can be demonstrated, in one reviewable pull request
- should need 25 tasks or fewer
- depends only on earlier slices
- adds nothing from later phases

Aim for 3 to 8 slices. An FR may span slices; say which part each one covers.

## Write `docs/phases/phase-XX-<name>.md`

If the file exists, update it and keep the status of slices that are done. Use `extension-eX-<name>.md` for an extension.

- **Goal** and **Non-goals**, from the brief
- **Slices** table: number, name, FRs, depends on, status (`planned`, `in progress` or `done`), and spec (empty until `/speckit-specify` creates the folder, then a link to it)
- One section per slice: what it delivers, FR and ADR ids, acceptance criteria, non-goals, and a ready-to-paste `/speckit-specify` prompt that names this file and the slice number
- **Coverage**: every FR and every acceptance criterion in the brief, mapped to a slice
- **Open questions**: only those that block a slice
- **Completion record**: empty until the phase is done

## Finish

Check that nothing in the coverage list is unmapped. Show the slice table and the open questions, then STOP for approval. Do not run `/speckit-specify`.
