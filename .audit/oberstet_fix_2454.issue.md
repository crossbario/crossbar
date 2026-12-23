Issue:    crossbario/crossbar#2454
Title:    Refuse to start with legacy WAMP-Cryptosign unless --insecure-legacy is given (node-key oracle hardening)
URL:      https://github.com/crossbario/crossbar/issues/2454
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-23T06:36:08Z
Comments: 0
Frozen:   2026-12-23T06:58:47Z by `just new-branch`
SHA-256:  6940be85d95d8942ed4c3ead54fb1eb236b799e3a4be9018e791afa119d02abc (of everything below the line)

---


## Summary

WAMP-Cryptosign2 (`cryptosign2`) removes the legacy WAMP-Cryptosign node-key
signing oracle (GHSA-c6c2-36h5-gwm3 / wamp-proto#585, LOW) **only when it is
used node-wide**. The node Ed25519 key is shared across the legacy
`cryptosign` and the new `cryptosign2` handlers, so a single legacy
`cryptosign` auth method configured on **any** listening transport re-exposes a
raw node-key signing oracle that **voids the cryptosign2 router proof
node-wide** — including on a separate, `cryptosign2`-only rlink listener.

Today this is only a documentation recommendation ("legacy cryptosign in a
listener = migration-only"). That is not enough: a partial migration looks
safe but is not. Before the 26.12.1 release, crossbar must make running legacy
`cryptosign` an **explicit, loud, opt-in** operator choice rather than a silent
default-safe assumption.

**This is a 26.12.1 release blocker** (must land before the tag).

## Background — why one legacy listener is enough

- cryptosign2 router proof: `sig_r = Ed25519_sign(sk_node, SHA256(T_router))`.
  The Ed25519 primitive signs the inner 32-octet digest with plain Ed25519.
- Legacy `cryptosign`: the router signs a client-supplied 32-octet
  `authextra["challenge"]` with the **same** `sk_node`, also plain Ed25519, and
  returns it during the handshake.
- Same key, same primitive, same 32-octet input width ⇒ the legacy handler is a
  raw signing oracle whose output is byte-identical in form to a cryptosign2
  router proof. An attacker computes `d = SHA256(T_router)` for the transcript
  they need (every field is known to them), feeds `d` to the legacy oracle on
  any endpoint that allows it, and gets a valid `sig_r` back.
- Domain separation does **not** help (the label is inside the hashed digest,
  which the attacker computes); the mandatory client nonce does **not** help
  (this is a fresh forgery, not a replay); channel-binding-required does **not**
  help (the attacker is the TLS endpoint the victim connects to). TLS channel
  binding and a TLS 1.3 minimum are worthwhile defence-in-depth, but they are
  **not** a substitute for removing legacy `cryptosign` node-wide.

## Proposed behavior

At node startup (config validation), detect any legacy `cryptosign` (and
`cryptosign-proxy`) auth method configured on **any** listening transport
(router worker transports and proxy worker transports), across all realms/roles.

If present:

1. **Loud startup banner.** Emit a prominent `INSECURE / LEGACY` warning on
   `crossbar start`, naming the offending worker(s) / transport(s) and stating
   that the legacy node-key signing oracle is reachable and voids cryptosign2
   node-wide (ref: GHSA-c6c2-36h5-gwm3 / wamp-proto#585).
2. **Refuse to start without explicit opt-in.** `crossbar start` exits with a
   clear error unless an explicit flag — working name `--insecure-legacy`
   (final name TBD) — is passed. With the flag, legacy `cryptosign` and
   `cryptosign2` may coexist in the same node config. This path exists **only**
   for migration, development, and testing — never a secure end state.

If no legacy `cryptosign` is configured anywhere, startup is unaffected and the
flag is a no-op (optionally warn if `--insecure-legacy` is passed but
unnecessary).

## Tasks

- [ ] **Node-key-signer sweep (release-gate audit, re-verify + widen).** Confirm
      the only unrestricted arbitrary-32-octet node-key signer reachable from a
      network peer is the legacy `cryptosign` path. Enumerate every caller of
      the node-key signer (`node/controller.py` `sign` → `secmod[1].sign`, and
      `sign_challenge`); check for **any other** place a signature over a
      ~32-octet value is produced with the node private key and returned to or
      influenced by a peer. (The fix_2431 §5 audit found a single legacy caller;
      this task re-verifies against current master and widens the lens beyond
      cryptosign.) Record the result in the PR.
- [ ] **Detection** in config validation (`common/checkconfig.py` and/or node
      startup): scan router + proxy transports for legacy `cryptosign` /
      `cryptosign-proxy` auth methods; collect the offending locations for the
      banner/error message.
- [ ] **CLI flag** plumbing: add `--insecure-legacy` (name TBD) to
      `crossbar start`; thread it to the startup/validation gate.
- [ ] **Banner + refusal**: loud `INSECURE / LEGACY` log message; refuse to
      start (clear, actionable error) when legacy is configured and the flag is
      absent.
- [ ] **Tests**: config with legacy cryptosign → refused without flag / starts
      with flag + banner; config with cryptosign2-only → unaffected; proxy
      transports covered; `cryptosign-proxy` covered.
- [ ] **Docs** (on this branch): document the gate and the `--insecure-legacy`
      flag in `docs/Security.rst` and `docs/Cryptosign-Authentication.rst`
      (migration-only framing).
- [ ] **CHANGELOG** (on this branch): add the enforcement/guardrail entry.

## Notes / decisions to confirm during implementation

- Final flag name (`--insecure-legacy` vs. alternative).
- Exact detection scope: confirm `cryptosign-proxy` is included and how proxy
  workers are walked.
- Whether the refusal is hard-fail at `crossbar start` or per-worker.

## References

- Public advisory: GHSA-c6c2-36h5-gwm3 / wamp-proto#585 (LOW).
- Related landed work: #2431 (cryptosign2 listener handler + oracle-free router
  proof), #2438 (cryptosign2 rlink).
- No working-exploit detail belongs in public docs/changelog.

---

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

