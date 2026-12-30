# Changelog

This project follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Changed

- Redesign the report. The conclusion now outranks the title, hairlines and space replace boxes, and one blue accent replaces the green and cream palette. Korean lines break at spaces.
- Show each summary chart's caption above the chart as its title.
- Draw charts in the report style, with one accent, gray for comparisons, value labels on count bars, and whole-number count axes.

### Added

- Add `plots.STYLE` so that figures drawn outside `plots.py` match the report.

## [0.6.1] - 2026-12-28

### Changed

- Ask how to treat unfinished records and zeros of unclear meaning when the choice could change a requested result. An inclusion or exclusion rule in the request settles only the records it names.
- Ask one open choice per turn. Build the report, summary, and charts after the user answers or defers each one.
- Ask for an input that the file lacks, such as a cutoff date, and show how many records it affects.
- Run evaluations through Claude Code by default. Claude Opus 5.6 grades Claude runs.
- Count an open hour as an hour when checking units.

### Added

- Add `--backend claude` to the evaluation harness. The analyst, user simulator, grader, and evidence mapper can run through Claude Code, with Claude Opus 5.6 as the default analyst.
- Add `--simulator-model`, `--simulator-effort`, `--grader-model`, and `--grader-effort`.
- Add `evals/batch_run.py` to run and grade a matrix of evaluations and resume it after an interruption or a usage limit.

### Fixed

- Read Claude Code tool calls in the leak check, the foreign skill check, and the analyst cost table.
- State the grade response format in the first grading prompt.

## [0.6.0] - 2026-11-30

### Fixed

- End the turn after asking which definition to use. Build the report, summary, and charts after the user answers or defers.
- Apply reuse approval only to the selected items. List new values outside the prior scope and ask about those that could change a result before delivery.

### Changed

- Ask about an open definition only if it could change a requested result or decision. Ask once per shared rule.
- Apply all proposed cleaning actions when the user approves “all”. Ask again only for a new action or a wider scope.

### Added

- Add install, update, and removal steps for the Claude desktop app, Claude Code, and Codex, with Windows notes.
- Add `prompted_rel` to give the analyst guidance on relative paths in chat.
- Add `--opening-style` and `--analyst-model` to the evaluation harness.
- Give each evaluation role a separate Codex home.
- Let `--prior-summary` load a private summary from `_private/`.
- Summarize the stress evaluation in both READMEs.

## [0.5.0] - 2026-11-26

### Added

- Windows support for running the skill scripts.
- A Claude desktop app ZIP that includes the project license.

### Changed

- Renamed the skill to Ask First EDA (`ask-first-eda`).
- Run analyses from the project folder and write reports and supporting files there.
- Strengthened checks on source references, chart metadata, and provenance. Cleaning audits account for row expansion and compare values with the source.
