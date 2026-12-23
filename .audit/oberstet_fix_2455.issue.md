Issue:    crossbario/crossbar#2455
Title:    Migrate the edge->master management uplink to WAMP-Cryptosign2 (remove node-key legacy-cryptosign leg C3)
URL:      https://github.com/crossbario/crossbar/issues/2455
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-23T07:31:45Z
Comments: 0
Frozen:   2026-12-23T11:17:18Z by `just new-branch`
SHA-256:  18870c3b57e08d453a3d5d063296ac847b28f0ea6726eca206636946026a3385 (of everything below the line)

---


## Summary

The edge->master **management uplink** currently authenticates with **legacy
WAMP-Cryptosign** using the **node Ed25519 key**, so the node key signs a
challenge chosen by the master end. In the node-key signing-oracle sweep for
#2454 this is leg **C3**: a client-direction legacy-cryptosign node-key signer
that is **hardwired to legacy** and has no cryptosign2 option, so it is not
removable by listener configuration. Migrating it to WAMP-Cryptosign2 is part
of making the claim "the node key never signs via legacy cryptosign anywhere"
true for the 26.12.1 release.

See the node-key sweep (companion to GHSA-c6c2-36h5-gwm3 / wamp-proto#585) and
the `--insecure-legacy` gate in #2454. This is the larger, master-personality
half that #2454 deliberately split out.

**26.12.1 release-gate item** (land before the tag).

## Current state

- Connecting side (edge): `edge/node/management.py` joins with
  ``authmethods=["cryptosign"]`` (:94) and signs the challenge at :116 with
  ``secmod[1].sign_challenge(...)`` (the node key).
- Accepting side (master): `master/node/authenticator.py` is a **custom
  dynamic authenticator** that permits only ``authmethod == "cryptosign"``
  (:292) and runs the legacy challenge flow by hand.

## Scope

1. **Accepting side (master dynamic authenticator).** Teach
   `master/node/authenticator.py` the full cryptosign2 **mutual** handshake:
   permit ``cryptosign2``; on HELLO resolve the edge principal by node pubkey;
   produce the **router proof** with the master's node key (reuse the
   oracle-free ``crossbar.sign_cryptosign2`` controller proc); return the
   CHALLENGE with ``nonce``/``pubkey``/``signature``/``channel_binding``; on
   AUTHENTICATE verify the edge's 64-byte detached client proof over the
   CLIENT label. Mirror `PendingAuthCryptosign2` (#2431) but inside the
   dynamic-authenticator shape.
2. **Connecting side (edge).** Switch `edge/node/management.py` to
   ``authmethods=["cryptosign2"]`` with a mandatory 32-byte client nonce;
   verify the master's router proof (optionally pin via ``trustroot``); sign
   the client proof with the node key (mirror `worker/rlink.py` C1, which uses
   ``crossbar.sign_cryptosign2_client``).
3. **Migration/compat.** Decide the posture: hard cutover (both ends upgrade
   together) vs. an explicit per-uplink legacy opt-in mirroring the rlink
   ``authmethod`` knob from #2438. Recommended: mirror rlink (default
   cryptosign2, explicit legacy opt-in) so mixed-version master/edge fleets can
   migrate, with the same downgrade guard (a cryptosign2 uplink must never sign
   a legacy challenge).
4. **Tests.** cfc management-uplink auth tests (mutual handshake, channel
   binding, router-proof ABORT, trustroot, legacy opt-in if kept); exercise via
   the cfctests / master-edge infra.
5. **Docs + CHANGELOG** on this branch.

## Notes

- The master is itself a Crossbar.io node, so it has ``secmod[1]`` to produce
  the router proof; no new key material is needed.
- The cryptosign2 transcript/label/verify primitives already exist in autobahn
  (``AuthCryptoSign2``, ``cryptosign2_digest``, ``CRYPTOSIGN2_LABEL_*``) and the
  oracle-free controller signers already exist in crossbar
  (``crossbar.sign_cryptosign2`` / ``sign_cryptosign2_client`` from #2431/#2438).
- Companion leg **C4** (proxy->backend) is handled on #2454.

## References

- Public advisory: GHSA-c6c2-36h5-gwm3 / wamp-proto#585 (LOW).
- #2454 (`--insecure-legacy` gate + sweep), #2431 (listener handler), #2438 (rlink).

---

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

