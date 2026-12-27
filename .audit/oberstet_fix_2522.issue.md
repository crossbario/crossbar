Issue:    crossbario/crossbar#2522
Title:    docs: rewrite DEVELOPERS.md as a practical task reference (lead with "head is gold")
URL:      https://github.com/crossbario/crossbar/issues/2522
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-27T06:24:02Z
Comments: 0
Frozen:   2026-12-27T06:24:38Z by `just new-branch`
SHA-256:  4319369f5c52ac1ac150e54fadc9282951275a9e6bcbedae2a200e95aea3d2e6 (of everything below the line)

---


## Problem

`DEVELOPERS.md` is stale and no longer useful to a developer getting started on
Crossbar.io itself. It still contains:

- a **Roadmap** for milestones `0.11.0`–`0.14.0` (we are at the `26.x` CalVer line);
- a **Coding Style** section referencing `make flake8_stats` and an example shell
  prompt from `thinkpad-t430s` / `python279`;
- a **Unicode** section built around Python 2 vs 3 and `six` (Crossbar.io is
  Python 3.12+ only).

None of it reflects how the code is actually built and tested today (uv-managed
`.venvs/`, `just` recipes, the WAMP release-train).

## Proposal

Replace `DEVELOPERS.md` wholesale with a short, practical reference for the tasks a
Crossbar.io developer actually runs, led by the single most useful thing during
release-train development: **how to get a "head is gold" environment** (current master
of all six WAMP packages) and how to verify you actually have one.

Sections:

1. **Running "head is gold"** — the three supported ways, each with its `just` recipe:
   - Way 1 — editable, from local sibling checkouts (`just install-dev-local`), for
     day-to-day development;
   - Way 2 — reproducible, from the `head-is-gold/` lock file in
     `autobahn-crossbar-fleet` (`uv sync --locked`), for pinned targets / CI / images;
   - Way 3 — from the GitHub master heads (`just install-dev-master`).
   Plus a **quick check**: `crossbar version` must show *both* `Crossbar.io` and
   `Autobahn` at the development version, with the note that `install-dev-locked` is
   *not* head (it uses crossbar's own `uv.lock`, i.e. the released autobahn).
2. **Everyday tasks** — a table of the common `just` recipes (`install-dev`,
   `install-dev-locked`, `version`, `check`, `test`, `docs`, `build`, `clean`) with a
   pointer to `just --list` for the rest.
3. **Coding style** — trimmed to what still holds (PEP 8, 119-col lines, naming,
   single-underscore for non-public), enforced by `just check`.

All recipe names in the draft are verified against the current `justfile`. No
time-specific commit SHAs are baked into the doc — it points developers at
`just head-is-gold-check` (fleet repo) and `git rev-parse HEAD` for exact evidence, so
the guide does not rot as master advances.

## Acceptance

- `DEVELOPERS.md` contains the three "head is gold" ways + `crossbar version` quick
  check, the everyday-tasks table, and the trimmed coding-style section.
- Every `just` recipe named in the doc exists in the `justfile`.
- The stale Roadmap / `make flake8_stats` / Python-2-`six` content is gone.
- `just check` passes (no lint regressions from the doc change).

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

