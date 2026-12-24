Issue:    crossbario/crossbar#2475
Title:    rlink: events and calls are not forwarded when caller/publisher disclosure is off
URL:      https://github.com/crossbario/crossbar/issues/2475
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-24T12:52:37Z
Comments: 0
Frozen:   2026-12-24T14:38:43Z by `just new-branch`
SHA-256:  a244d527930366b1cc558ca3d893a1b45ad38c2c771b8eb9384644babddd6178 (of everything below the line)

---


## Problem

Router-to-router links (rlinks) only work when `disclose` is enabled for the role of the caller or publisher. `disclose` is off by default.

Measured on two nodes with an rlink in each direction, and `disclose` set to `false` for all roles:

| Action | Result |
|---|---|
| publish on node 0, subscriber on node 1 (and reverse) | the event does not arrive; `AssertionError` (`assert details.publisher is not None`) in the log |
| call from node 0 to a procedure on node 1 (and reverse) | the caller gets `Internal error attempting rlink forwarding` |

With `disclose` set to `true`, the same events and calls arrive.

## Cause

Two different things are tied to the same setting:

1. **Disclosure to the receiving client**: whether a callee or subscriber sees who called or published. This is what `disclose` is for.
2. **Routing information between routers**: the originating session (session ID, authid, authrole) and the rlink sessions passed on the way, in `forward_for`. Routers always need it.

`Broker` and `Dealer` drop both when `disclose` is off, and the rlink then has no originator to forward (`src/crossbar/worker/rlink.py`, `on_event` and `on_call`).

## Expected behaviour

- Rlink sessions always receive the originator and `forward_for`, regardless of `disclose`.
- `disclose` only controls what the final callee or subscriber sees. With `disclose` off, that client gets neither the caller/publisher fields nor `forward_for`, since the first entry of `forward_for` is the originator.
- On the router of the final receiver, the `disclose` setting of the rlink role applies, as this is the session the message arrives on.

## Tests

Two nodes, both directions, events and calls, with `disclose` on and off: the message always arrives, and the identity is visible to the receiving client only with `disclose` on.

## Related

- #2369: only rlink sessions may set `forward_for`
- #2132: wrong authid of the caller over an rlink (fixed)

---

## Comments at freeze (0)

