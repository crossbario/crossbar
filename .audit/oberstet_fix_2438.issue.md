Issue:    crossbario/crossbar#2438
Title:    WAMP-Cryptosign2 (part 3): migrate router-to-router links (rlink) to cryptosign2
URL:      https://github.com/crossbario/crossbar/issues/2438
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-15T21:38:44Z
Comments: 0
Frozen:   2026-12-15T21:39:28Z by `just new-branch`
SHA-256:  1d82d259af7fb16944ce55bb174eb6e0f9e66ab601bae604641151f1bcc29e90 (of everything below the line)

---

## Summary

Follow-up to **#2431** (now closed), which landed the crossbar half of WAMP-Cryptosign2:
the `PendingAuthCryptosign2` / `PendingAuthCryptosign2Proxy` router handler (static-principal
path), the oracle-free router-proof controller proc `crossbar.sign_cryptosign2(...)`, config
validation for `cryptosign2` / `cryptosign2-proxy`, and 10 handler tests. Autobahn's half landed
in crossbario/autobahn-python#2096 + #2100.

What #2431 deliberately left out (it was already large) is the **router-to-router link (rlink)**
path. Today the connecting side of an rlink still authenticates with the **legacy `cryptosign`**
method and signs through the node key via `sign_challenge`. This issue tracks migrating rlink —
the crossbar↔crossbar leg — to `cryptosign2`, and making it the default for rlink listeners.

This is the leg that matters most for GHSA-c6c2-36h5-gwm3 / wamp-proto#585: the confirmed
channel-binding-malleability + node-key signing-oracle class was reproduced on exactly the
router-to-router trust surface. cryptosign2 closes it structurally (non-malleable hashed channel
binding, per-direction domain separation, oracle-free proofs, mandatory client nonce), but only
once rlink actually uses it.

## Background: what rlink does today (legacy cryptosign)

`src/crossbar/worker/rlink.py`, connecting side (`RLinkRemoteSession`):

- `onConnect()` (L586): hardcodes `authmethods = ["cryptosign"]` (L595), resolves the TLS
  channel-binding type by negotiated TLS version (`tls-exporter` on 1.3 / `tls-unique` on <=1.2 /
  `None`, from #2037), and joins with `authextra` (L614–632) carrying `pubkey`, `trustroot: None`
  (never implemented), `challenge: None` (router-authentication, never implemented), and
  `channel_binding`.
- `onChallenge()` (L654): on a `cryptosign` challenge, signs via
  `self._router_controller.sign_challenge(challenge, channel_id, channel_id_type)` (L669) — the
  worker controller (`src/crossbar/worker/controller.py:397`) delegating to the node controller
  (`src/crossbar/node/controller.py:459`). Note the two unimplemented TODOs: the router is never
  authenticated back to the connecting side, and no trustroot is pinned.

The oracle-free router-proof proc already exists for the listener handler but is **ROUTER-label
only**: `crossbar.sign_cryptosign2(...)` (`src/crossbar/node/controller.py:493`) forces
`CRYPTOSIGN2_LABEL_ROUTER`, fills `pubkey_router` / `authmethod` from the node itself, and signs
`SHA-256` of the structured transcript. There is no client-direction equivalent yet.

## Goal

Make rlink speak `cryptosign2` end-to-end, mutually authenticated, with the oracle-free property
preserved on both ends, and default rlink listeners to `cryptosign2`-only. Close the two standing
TODOs (router authentication + trustroot pinning) as part of the migration.

## Scope / tasks

**T4.1 — Client-side oracle-free node-key signer.**
Add a CLIENT-direction counterpart to `sign_cryptosign2` on the node controller (mirroring the
existing ROUTER proc): force `CRYPTOSIGN2_LABEL_CLIENT`, fill `pubkey_client` from the node's own
key, force `authmethod`, build the digest from the structured transcript, sign with the node key.
The label and the signing party's own pubkey must be forced here (never caller-supplied), so the
node key can never be coerced into signing a router-direction (reflectable) proof or caller-chosen
bytes — same invariant the ROUTER proc upholds. Route it through the worker controller like
`sign_challenge`.

**T4.2 — Connecting side: cryptosign2 in `onConnect` / `onChallenge`.**
- `onConnect`: request `authmethods = ["cryptosign2"]`; generate a mandatory 32-byte client nonce
  `n_c` and put it (hex) in `authextra`; keep the existing TLS channel-binding-type resolution;
  pass through a pinnable `trustroot` (see T4.4).
- `onChallenge`: on a `cryptosign2` challenge, read the router's `nonce_router`, `pubkey_router`,
  router proof and `channel_binding` type from `challenge.extra`; verify the router proof over the
  ROUTER-labeled transcript via autobahn `cryptosign2_verify`; enforce the trustroot pin and the
  channel-binding-type match (abort on mismatch); then produce the client proof over the
  CLIENT-labeled transcript via the T4.1 proc and return the 64-byte detached signature.
- Mirror the exact frozen transcript field set/order used by the listener handler and autobahn —
  do not reconstruct it differently (single source of truth is autobahn's `cryptosign2_build_transcript`).

**T4.3 — Listener default: cryptosign2-only.**
Default the rlink listener (the accepting router transport) to accept `cryptosign2` only, so a
freshly configured rlink is secure-by-default. Legacy `cryptosign` on rlink remains possible only
as an explicit, auditable opt-in (migration), consistent with the "new method is an explicit
allow-list decision, not a strippable in-band flag" design from #2431.

**T4.4 — Router authentication + trustroot pinning (close the TODOs).**
Wire the previously-unimplemented `trustroot` so the connecting side can pin the expected router
public key (hard-coded in config / CLI), and make the mutual `cryptosign2` handshake the mechanism
that authenticates the router back to the connector (the router proof from T4.2). `trustroot:
None` means "no pin" (accept any router key) and must be a conscious configuration, not the silent
default for a security-sensitive rlink.

**T4.5 — Tests.**
Extend `src/crossbar/worker/test/test_rlink_channel_binding.py` (and/or a new rlink cryptosign2
test) to cover: mutual cryptosign2 rlink handshake with and without TLS channel binding; router
proof verified on the connecting side; tampered/reflected router proof rejected (abort); trustroot
match vs mismatch; channel-binding-type mismatch rejected; and that the node key is never used as
an arbitrary-bytes oracle on either end. Add at least one rlink integration test exercising the
default (cryptosign2-only) listener.

**T2 (doc note, folded in here).**
Document that legacy `cryptosign` in a **listener** is not recommended and is supported for
**migration only** — both for rlink and for the general router handler. This is the documentation
counterpart to the #2431 §5 decision to *defer* the legacy-oracle mitigation (single caller,
cryptosign-only, rlink→cryptosign2-only), not to remove legacy cryptosign.

## Non-goals

- No change to the deferred legacy-cryptosign node-key-oracle mitigation itself (gate-compliant
  per #2431 §5; this issue only moves rlink *off* the legacy path and documents the recommendation).
- Dynamic-principal cryptosign2 authenticator (the #2431 handler covers the static path; dynamic
  stays a separate follow-up).
- No new wire fields or signaling beyond the frozen cryptosign2 transcript and the existing WAMP
  `HELLO.Details.authmethods` negotiation.

## Acceptance criteria

- A default-configured rlink between two crossbar nodes authenticates mutually over `cryptosign2`,
  with the router authenticated back to the connector and (optionally) a pinned trustroot.
- The node key signs only forced-label, structured transcripts on both ends — no arbitrary-bytes
  path reachable from the rlink flow.
- Legacy `cryptosign` rlink still works but only as an explicit opt-in; listeners default to
  cryptosign2-only.
- All new/updated tests green on CPython 3.12 (unit + the rlink integration test); existing rlink
  and cryptosign/cryptosign2 tests unregressed.

## References

- Closed: #2431 (crossbar cryptosign2 router handler + oracle-free ROUTER proof + config), #2096 /
  #2100 (autobahn cryptosign2 core + client class + wire plumbing).
- Security: GHSA-c6c2-36h5-gwm3, wamp-proto#585, TLS channel binding #2037.
- Code: `src/crossbar/worker/rlink.py` (onConnect L586, authmethods L595, authextra L614–632,
  onChallenge L654, sign_challenge call L669); `src/crossbar/node/controller.py`
  (`sign_cryptosign2` ROUTER proc L493, legacy `sign_challenge` L459); `src/crossbar/worker/controller.py`
  (`sign_challenge` L397); `src/crossbar/router/auth/cryptosign.py` (`PendingAuthCryptosign2`);
  `src/crossbar/worker/test/test_rlink_channel_binding.py`.

---

## Comments at freeze (0)

