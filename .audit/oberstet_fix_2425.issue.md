Issue:    crossbario/crossbar#2425
Title:    Harden: default Flask DEBUG off in network/_web.py (GHSA-wg77-wwvp-h2pp)
URL:      https://github.com/crossbario/crossbar/issues/2425
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-11-30T14:56:33Z
Comments: 0
Frozen:   2026-11-30T14:57:40Z by `just new-branch`
SHA-256:  404e4076400ca9a2ce52af43efa6f2ed4455030195ea3cdb5ec362685aefafaf (of everything below the line)

---


## Summary

`src/crossbar/network/_web.py` hardcodes `app.config["DEBUG"] = True` at module
import. That is an unsafe default (CWE-489, "active debug code") and should
default **off**, with debug remaining an explicit opt-in via the module's
existing `--debug` flag (which already defaults to off).

Reported privately as GHSA-wg77-wwvp-h2pp. (Public issue filed to track the
hardening change; the advisory's severity/response is handled separately.)

## Scope correction (not the reported critical RCE)

The report claims "unauthenticated RCE via the Werkzeug debugger console". That
does **not** apply to Crossbar.io:

- The Werkzeug interactive debugger (the RCE vector) is only mounted by
  `app.run(debug=True)` / `run_simple(use_debugger=True)` (which wrap
  `DebuggedApplication(evalex=True)`). This module does neither — the Flask app
  is served **only** as a bare WSGI callable via Twisted `WSGIResource`, which
  never installs the debugger middleware. There is no `app.run` / `run_simple` /
  `DebuggedApplication` anywhere in `src/crossbar/network/`.
- The module is the standalone XBR Network onboarding website (the `network`
  personality), not the WAMP router that `crossbar start` runs. It is not even
  importable in a default install (optional deps such as `cid` are absent).

So the realistic classification is **low-severity hardening**, not a critical
RCE. This issue just removes the unsafe default.

## Fix (RED/GREEN)

- RED: `src/crossbar/test/test_network_web_debug.py` — a source-guard test
  (reads `_web.py` via `crossbar.__file__` without importing the network
  package) asserting no hardcoded `DEBUG=True` and a secure default `False`.
- GREEN: `_web.py` → `app.config["DEBUG"] = False`.

Prepared locally (RED/GREEN, ruff + ty + test green); to be re-applied onto the
audit-file branch cut for this issue. Ships in crossbar 26.11.1.

Note: This issue was drafted with AI assistance (Claude Code).

---

## Comments at freeze (0)

