# Crossbar.io — Developer Guide

Working notes for developing **Crossbar.io itself** — not for building applications
on top of it (those docs live at https://crossbar.io/docs/).

Tasks below are `just` recipes run from the repository root; `just --list` shows the
full set. Python environments are created under `.venvs/` via
[uv](https://docs.astral.sh/uv/); the default set is `cpy315 cpy314 cpy313 cpy312`.
Pass a venv name to any recipe (`just install-dev cpy314`); omit it to auto-detect
from the system Python.

## Running "head is gold"

"Head is gold" means *the current master of all six WAMP packages* — txaio,
autobahn-python, zlmdb, cfxdb, wamp-xbr, crossbar — installed together as one
environment. During a release train, master can be ahead of the latest PyPI release
(e.g. crossbar and autobahn at `26.12.2.dev1` while the siblings are still at their
`26.12.1` releases), so a plain install from PyPI will *not* give you head.

Three ways to get a head environment, depending on what you need.

### Way 1 — editable, from local sibling checkouts (for development)

With the five siblings checked out next to the crossbar checkout (`../txaio`,
`../autobahn-python`, `../zlmdb`, `../cfxdb`, `../wamp-xbr`):

    just install-dev-local cpy314
    .venvs/cpy314/bin/crossbar version

Installs crossbar and all five siblings editable, so Python changes in any checkout
take effect at the next `crossbar start`. Re-run after changing dependencies,
versions, or native (NVX) code.

- Installs **whatever each sibling has checked out** — it does *not* verify master.
  Check each first: `git -C ../<pkg> rev-parse --abbrev-ref HEAD`.
- A missing sibling is only a warning; that package then comes from PyPI.
- Third-party deps resolve fresh at install time, so the result is **not reproducible**.

### Way 2 — reproducible, from the lock file (for pinned targets)

The `head-is-gold/` project in the
[`autobahn-crossbar-fleet`](https://github.com/crossbario/autobahn-crossbar-fleet)
repo carries a `uv.lock` pinning the six to exact commits plus hashes for every other
dependency:

    cd autobahn-crossbar-fleet/head-is-gold
    uv sync --locked
    .venv/bin/crossbar version

`just head-is-gold-check` (from that repo's root) lists the pinned commits. Recommended
whenever reproducibility matters (CI, image builds, shared targets).

### Way 3 — from the GitHub master heads (no checkouts needed)

    just install-dev-master cpy314

Installs the five siblings straight from their GitHub `master` heads (override the ref
with `WAMP_SIBLING_REF`). Takes whatever master is at that moment — **not reproducible**.

### Quick check (any way)

    .venvs/<venv>/bin/crossbar version

`crossbar version` prints every component's installed version. For a head environment,
**both** `Crossbar.io` and `Autobahn` must show the development version (e.g.
`26.12.2.dev1`). If Autobahn shows the last release (e.g. `26.12.1`), you have the PyPI
autobahn, not head — each line reports the installed package's own version,
independently of crossbar. The version string alone does not prove the commit (`.dev1`
is unchanged across many landings); for exact evidence use the lock commits (Way 2) or
`git rev-parse HEAD` in each checkout.

> `just install-dev-locked` is **not** head: it uses crossbar's own `uv.lock`, so
> autobahn comes from the last PyPI release without the changes made on master since.

## Everyday tasks

| Task | Command |
|------|---------|
| Install crossbar editable + dev deps (fresh resolve) | `just install-dev [venv]` |
| Install exactly as pinned in `uv.lock` (what `uv sync --frozen` deploys get) | `just install-dev-locked [venv]` |
| Print the source version | `just version` |
| Lint / format / type / security checks | `just check [venv]` |
| Run the test suite (trial + pytest + functional) | `just test [venv]` |
| Build the docs | `just docs [venv]` (view: `just docs-view`) |
| Build sdist + wheel | `just build [venv]` |
| Clean build artifacts | `just clean` |

Run `just --list` for everything else (per-check recipes, smoke/universe tests,
release helpers).

## Coding style

- [PEP 8](https://www.python.org/dev/peps/pep-0008); 4-space indents; max line length **119**.
- `CamelCase` classes, `snake_case` functions/variables/members, `UPPERCASE` constants.
- Non-public names carry a single leading underscore.
- Enforced by `just check` (format + typing + security).
