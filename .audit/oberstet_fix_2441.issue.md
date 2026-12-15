Issue:    crossbario/crossbar#2441
Title:    Dev-release discussion post advertises stale Python support (3.11–3.14 / PyPy 3.11)
URL:      https://github.com/crossbario/crossbar/issues/2441
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-15T22:11:08Z
Comments: 0
Frozen:   2026-12-15T23:57:18Z by `just new-branch`
SHA-256:  94ccd79839a495834418c70c6e2fed3231d2f7833c820d454163bebf7d9d9c78 (of everything below the line)

---

## Summary

The auto-generated development-release summary posted to GitHub Discussions (e.g.
https://github.com/crossbario/crossbar/discussions/2439) lists an outdated set of
supported Python runtimes. The text comes from the repo-local template
`.github/templates/discussion-post.md.j2` (lines 13–14), which still reads:

```
**Python Support:**
- CPython 3.11, 3.12, 3.13, 3.14
- PyPy 3.11
```

This is stale on both ends: CPython 3.11 and PyPy 3.11 were dropped at the 26.12.1
`requires-python >= 3.12` floor move (crossbario/crossbar#2429, autobahn#1963/#2091),
and CPython 3.15 + PyPy 3.12 were added.

## Expected

Match the actual package metadata and CI matrix:

- `pyproject.toml`: `requires-python = ">=3.12"`; classifiers list CPython 3.12,
  3.13, 3.14, 3.15 + PyPy.
- `.github/workflows/main.yml`: matrix runs 3.12 / 3.13 / 3.14 / 3.15 plus a
  PyPy 3.12 community-router leg.

So the template should read:

```
**Python Support:**
- CPython 3.12, 3.13, 3.14, 3.15
- PyPy 3.12
```

## Scope

- Fix the two lines in `.github/templates/discussion-post.md.j2`.
- Docs-only / template-only; no code or dependency change. Verified against
  `pyproject.toml` and `main.yml` on master.

## Note

This is cosmetic metadata in the discussion post only (the wheel itself is
`py3-none-any` and unaffected). Low priority, but worth keeping honest so users
don't read a wrong support matrix. Already-posted discussion posts are not
regenerated; the fix applies to future dev/stable release posts.

---

## Comments at freeze (0)

