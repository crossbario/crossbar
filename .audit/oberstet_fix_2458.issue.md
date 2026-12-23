Issue:    crossbario/crossbar#2458
Title:    Migrate the proxy->backend connection to WAMP-Cryptosign2 (remove node-key legacy-cryptosign leg C4)
URL:      https://github.com/crossbario/crossbar/issues/2458
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-23T11:26:52Z
Comments: 0
Frozen:   2026-12-23T12:20:41Z by `just new-branch`
SHA-256:  3ad115cffa018de290c28b526ee034371a03fdbd174ae02e8afa943b2b211d4a (of everything below the line)

---


## Summary

The **proxy worker** authenticates to its **backend router** using **legacy
WAMP-Cryptosign** (`cryptosign` / `cryptosign-proxy`) with the **node Ed25519
key**, so the node key signs a challenge chosen by the backend end. In the
node-key signing-oracle sweep for #2454 this is leg **C4**: a client-direction
legacy-cryptosign node-key signer that is **hardwired to legacy** and has no
cryptosign2 option, so it is not removable by listener configuration. Migrating
it to WAMP-Cryptosign2 is part of making the claim "the node key never signs
via legacy cryptosign anywhere" true for the 26.12.1 release.

Unlike the management uplink (C3, #2455), **both peers of the cryptosign2-proxy
handshake already exist** — the only work is on the proxy **connecting** side:

- autobahn connecting authenticator: `AuthCryptoSign2Proxy` (name
  ``cryptosign2-proxy``) is already in the `create_authenticator` registry
  (`src/autobahn/wamp/auth.py:91,401`).
- crossbar backend accepting side: `PendingAuthCryptosign2Proxy` is already
  registered in both `AUTHMETHOD_MAP` and `AUTHMETHOD_PROXY_MAP`
  (`src/crossbar/router/auth/__init__.py:84,86`; handler at
  `router/auth/cryptosign.py:807`).

So C4 is **connecting-side only** and is the smaller half that #2454 split out.

See the node-key sweep (companion to GHSA-c6c2-36h5-gwm3 / wamp-proto#585) and
the `--insecure-legacy` gate in #2454. Companion leg C3 (management uplink) is
#2455.

**26.12.1 release-gate item** (land before the tag).

## Current state (connecting side, legacy)

Two proxy->backend connecting paths sign with the node key via legacy
cryptosign (node key loaded by `_read_node_key`, `proxy.py:1066`/`:1244`):

1. **Backend session (`cryptosign-proxy`).** When the backend `auth` offers
   ``cryptosign-proxy``, the proxy builds
   ``create_authenticator("cryptosign-proxy", privkey=key["hex"], ...)``
   (`proxy.py:1088`, and the connecting-config variant at `:1247`).
   `ProxyBackendSession.onChallenge` (`:954`) maps the ``cryptosign-proxy``
   challenge to a ``cryptosign`` challenge and signs via autobahn's legacy
   `AuthCryptoSignProxy` -> `sign_challenge`.
2. **`AuthenticatorSession` (`cryptosign`).** The proxy's connection to a
   dynamic-authenticator component joins with ``authmethods=["cryptosign"]``
   (`proxy.py:1181`) and signs the backend's challenge in-process with
   ``self._key.sign_challenge(...)`` (`:1191`), key from ``config.extra["key"]``
   (`:1162`).

Both are **legacy only — no cryptosign2 option** in 26.12.1 (cryptosign2 landed
only for the listener #2431 and rlink #2438). The backend supplies the
challenge; normally a trusted intra-node UDS/loopback leg, but proxy workers can
also connect to backend routers on **other nodes** in a web-cluster/router-cluster,
so a mixed-version cluster is possible during a rolling upgrade.

## Scope (connecting side only)

1. **Backend session path.** Prefer ``cryptosign2-proxy`` when the backend
   `auth` offers it: build
   ``create_authenticator("cryptosign2-proxy", privkey=key["hex"], authextra=...)``
   with a mandatory 32-byte client nonce (the node key then signs the
   oracle-free CLIENT-labeled structured transcript in-process, never a
   caller-chosen challenge). Add the ``cryptosign2-proxy`` -> ``cryptosign2``
   analog of the `onChallenge` remap at `proxy.py:954` (or let
   `AuthCryptoSign2Proxy` carry it, whichever is cleaner). Keep
   ``cryptosign-proxy`` as a **negotiated fallback** for mixed-version clusters
   (announce cryptosign2-proxy preferentially; the existing
   ``authmethods = list(backend._authenticators.keys())`` announcement at
   `:359` already allows offering both).
2. **`AuthenticatorSession` path.** Switch `onConnect` to
   ``authmethods=["cryptosign2"]`` (`:1181`) and replace the
   ``sign_challenge`` call (`:1191`) with the cryptosign2 client-proof flow
   (mirror `worker/rlink.py` C1: structured transcript + nonce, no legacy
   challenge). Backend authenticator realm already accepts cryptosign2 via the
   listener handler.
3. **Downgrade guard.** A cryptosign2(-proxy) connecting session must **never**
   fall back to signing a legacy challenge with the node key (mirror the rlink
   guard, `rlink.py:688,760`), so negotiation cannot be forced back onto the
   oracle. Fallback to legacy is allowed only as an explicit, logged
   mixed-version step, not silently.
4. **Tests.** Proxy->backend auth functests: cryptosign2-proxy handshake
   (single-node UDS/loopback and cross-node TCP), nonce presence, backend
   router-proof / client-proof verify, mixed-version negotiation
   (cryptosign2-proxy preferred, cryptosign-proxy fallback), downgrade-guard
   refusal. Exercise via the existing proxy functest infra.
5. **Docs + CHANGELOG** on this branch.

## Notes

- No new key material and no autobahn or backend changes are needed: the
  cryptosign2-proxy authenticator (autobahn) and PendingAuthCryptosign2Proxy
  (crossbar backend) already exist and are registered. This issue is purely the
  proxy connecting side in `src/crossbar/worker/proxy.py`.
- Related: `worker/rlink.py:620` carries a ``# FIXME: use cryptosign2-proxy``
  for the rlink proxy connection — same connecting-side migration; fold in or
  file alongside.
- Once C3 (#2455) and C4 land, the "node key never signs via legacy cryptosign
  anywhere" claim holds for every client-direction leg, and `start_cfx` /
  master deployments no longer need ``--insecure-legacy`` for these internal
  legs.

## References

- Public advisory: GHSA-c6c2-36h5-gwm3 / wamp-proto#585 (LOW).
- #2454 (`--insecure-legacy` gate + sweep), #2455 (C3 management uplink),
  #2431 (listener handler), #2438 (rlink).

---

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

