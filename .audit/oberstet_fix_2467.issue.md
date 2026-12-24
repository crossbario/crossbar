Issue:    crossbario/crossbar#2467
Title:    rlink: a failed call is returned to the caller as a successful `None` result
URL:      https://github.com/crossbario/crossbar/issues/2467
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-24T10:35:03Z
Comments: 0
Frozen:   2026-12-24T16:26:12Z by `just new-branch`
SHA-256:  751fcaa4a1fc0c27b38b79e50d9cf5e3910829dcc213defaf368ca074ae602e7 (of everything below the line)

---


## Summary

When a client calls a procedure over a router-to-router link (rlink), and the procedure
raises an error, the caller does not get the error. It gets a **successful result with the
value ``None``**.

## Observed

Two nodes connected by rlinks in both directions, as in
``test/functests/cbtests/test_cb_rlink.py``. A callee on node 0 registers a procedure which
raises ``ApplicationError("com.example.denied", "no access")``:

| Caller | What the caller gets |
|---|---|
| on node 0 (same node) | ``ApplicationError`` ``com.example.denied`` |
| on node 1 (over the rlink) | result ``None`` |

Measured on the current 26.12.1 development code.

## Why it matters

The caller cannot tell a failure from success. For example, a procedure that refuses a
request ("no access", "invalid amount") looks as if it had accepted it. The same
application behaves differently depending on which node its clients are connected to.

## Cause

``BridgeSession._setup_invocation_forwarding()`` in ``src/crossbar/worker/rlink.py``: the
handler ``on_call()`` catches the error of the forwarded call, logs it, and returns. Returning
from the handler is a successful result. There are four such paths:

- ``TransportLost`` (the link went down during the call)
- ``ApplicationError`` (the procedure, or the other router, returned an error)
- any other exception
- "already forwarded": a call that comes with ``forward_for`` set is skipped with a plain
  ``return``. From reading the code, not tested.

## Scope

1. ``ApplicationError``: pass on to the caller unchanged: error URI, args and kwargs.
2. ``TransportLost``, other exceptions, and a skipped call: return an error, with a defined
   error URI.
3. Functional tests on two nodes, in both directions: an application error with args and
   kwargs, an error from the other router (e.g. not authorized), and the link going down
   during a call.
4. Changelog entry: applications will now see errors that were hidden before.

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

