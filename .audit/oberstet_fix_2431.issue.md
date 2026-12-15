Issue:    crossbario/crossbar#2431
Title:    Support WAMP-Cryptosign2; remove node-key signing oracle; per-endpoint authmethod policy; rlink defaults to cryptosign2-only
URL:      https://github.com/crossbario/crossbar/issues/2431
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-14T17:32:37Z
Comments: 0
Frozen:   2026-12-14T17:36:40Z by `just new-branch`
SHA-256:  71f61b6c5af6f7f84405a79e4972469fca8c9f31d1a01c2a786eb4dabfc94f86 (of everything below the line)

---

## Summary

Router-side support for the new **`cryptosign2`** authentication method (autobahn-python issue
tracks the protocol/library half). This closes the WAMP-Cryptosign signing-oracle chain
(GHSA-c6c2-36h5-gwm3 / wamp-proto#585) on crossbar:

1. Add a `PendingAuthCryptosign2` handler implementing the non-malleable, domain-separated,
   oracle-free construction.
2. Remove the node-key signing oracle on the new path, and gate/handle it on the legacy path.
3. Make per-endpoint authmethod selection an explicit allow-list policy.
4. Default the **rlink** (router-to-router) listener to **cryptosign2-only** — the router↔router
   leg that the signing-oracle chain targets.

Depends on the autobahn-python `cryptosign2` issue (crossbar consumes autobahn's cryptosign).

## Background

The legacy `cryptosign` handler (`src/crossbar/router/auth/cryptosign.py`) signs a client-supplied
`authextra["challenge"]` with the **node** Ed25519 key via `crossbar.sign`
(`src/crossbar/node/controller.py` → `secmod[1].sign`, an unrestricted node-key signer) — a
signing oracle for attacker-chosen bytes. Combined with the malleable XOR channel binding and the
absence of domain separation, this enabled a confirmed router↔router (rlink) authentication
bypass. cryptosign2 fixes all three structurally; see the autobahn-python issue for the
construction.

## Tasks

### 1. `PendingAuthCryptosign2` handler
- [ ] New `PendingAuthCryptosign2` (+ proxy variant) in `router/auth/cryptosign.py`.
- [ ] CHALLENGE: compute router nonce `n_r`, produce the **router proof signature** over the
      router-labeled transcript (mutual auth without the oracle — the router signs *its own*
      transcript, never client-supplied bytes).
- [ ] AUTHENTICATE: verify the client's detached signature over the client-labeled transcript;
      enforce the channel-binding type/id **coupling** (half-null pair → ABORT).
- [ ] If requested realm/authid/authrole were bound by the client, enforce assigned==requested.
- [ ] Leave `PendingAuthCryptosign` (legacy) in place, unchanged except item 2.

### 2. Node-key signing oracle — RELEASE GATE
- [ ] **Enumerate every caller** of the node-key signer (`controller.py` `sign` → `secmod[1].sign`).
      The node key is shared across the old and new handlers, so the legacy oracle stays reachable
      node-wide on any node that allows old `cryptosign` on any endpoint.
  - If it only ever signs cryptosign challenges → the minimal legacy mitigation may be deferred
    (legacy forgeries satisfy only old-cryptosign verifiers; rlinks go cryptosign2-only).
  - If it signs **anything else** → land the minimal mitigation now: refuse to node-key-sign a
    client-supplied `challenge` on client transports / narrow `crossbar.sign` usage.
- [ ] Document that using `cryptosign` in a listening endpoint's `authmethods` is **not
      recommended / migration-only**.

### 3. Per-endpoint authmethod policy
- [ ] Config schema: per-endpoint/role authmethod **allow-list** supporting the three postures —
      new-only (`["cryptosign2"]`), old-only (`["cryptosign"]`), both (transition aid).
- [ ] `channel_binding: required` config (promote binding from optional), reusing 26.11.1 logic.
- [ ] Configurable minimum TLS version (1.2/1.3), selecting `tls-unique` / `tls-exporter`.

### 4. rlink defaults
- [ ] rlink listener defaults to **cryptosign2-only**. TLS 1.3 + `tls-exporter` +
      channel-binding-required is the **recommended** (not forced) config, documented as excluding
      TLS-intercepting intermediaries. Binding-less TLS 1.3 (to permit legitimate enterprise
      TLS-intercepting intermediaries) and no-TLS over UDS (single host / testing) remain
      supported; no-TLS over a network is test-only.

### 5. Tests
- [ ] cryptosign2 mutual-auth round trip (static + dynamic authenticators).
- [ ] Router no longer signs client-chosen bytes on the cryptosign2 path (oracle closed).
- [ ] Channel-binding type/id coupling (half-null → ABORT); downgrade-to-none detectable.
- [ ] Per-endpoint policy: new-only rejects an old-only client; both negotiates correctly.
- [ ] rlink defaults: cryptosign2-only; recommended-config smoke.
- [ ] Legacy `cryptosign` behavior unchanged (regression).

## Refs
GHSA-c6c2-36h5-gwm3, wamp-proto#585, autobahn-python cryptosign2 issue, RFC 5929, RFC 9266.

---

## Comments at freeze (0)

