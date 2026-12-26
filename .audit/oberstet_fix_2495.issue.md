Issue:    crossbario/crossbar#2495
Title:    Start next development version 26.12.2.dev1
URL:      https://github.com/crossbario/crossbar/issues/2495
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-26T06:46:25Z
Comments: 0
Frozen:   2026-12-26T06:47:12Z by `just new-branch`
SHA-256:  e0e4acb9f7d349b07882838818aa953b6e6e8c3f7bb93d88ff2f157f07ece41b (of everything below the line)

---


26.12.1 is released (tag `v26.12.1`, [PyPI](https://pypi.org/project/crossbar/26.12.1/)), but `master` still has the version 26.12.1. Builds from `master` must have a higher version than the release.

## Scope

- [ ] Set the version to `26.12.2.dev1` in `pyproject.toml`, `src/crossbar/_version.py` and `uv.lock` (as `just bump-next 26.12.2.dev1` does). In `uv.lock`, only the version of crossbar itself changes.
- [ ] `docs/changelog.rst`: add a section for 26.12.2.
- [ ] `docs/releases.rst`: correct the link to the GitHub release of 26.12.1. It must be `releases/tag/v26_12_1`, as for the releases before. The current link, `releases/tag/v26.12.1`, shows only the bare tag, without the release files.

## Not in scope

- The minimum versions of txaio, autobahn, zlmdb, cfxdb and xbr stay as they are.
- No new release key and codename: both are per month, and the ones for 26.12 are there.

## Acceptance criteria

- [ ] `crossbar version` shows 26.12.2.dev1, still with the codename "Move On Up".
- [ ] `uv lock --check` passes.
- [ ] CI is green.

---

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

