Issue:    crossbario/crossbar#2449
Title:    docs: add a "Security" hub page tying together TLS, channel binding and WAMP-Cryptosign2
URL:      https://github.com/crossbario/crossbar/issues/2449
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-19T05:04:41Z
Comments: 0
Frozen:   2026-12-19T05:05:31Z by `just new-branch`
SHA-256:  5ccf3abe719b253943f4738a200171ed8709bb829a3841a3d0607ca46c6453a6 (of everything below the line)

---


## Problem

The transport-security and authentication story is well documented *per page*
(`Cryptosign-Authentication.rst`, `SSL-TLS-Interception-Proxies.rst`,
`TLS-Certificates.rst`, `Secure-WebSocket-and-HTTPS.rst`,
`Transport-Endpoints.rst`), but it is **fragmented**:

- The `administration-guide/index.rst` toctree splits the topic across two
  separate captions - **Authentication** (Cryptosign etc.) and **Security**
  (TLS certs, interception proxies) - so the auth half and the TLS-transport
  half never meet on one page.
- `docs/Security.rst` already exists but is a dead `:orphan:` stub (three
  external IoT whitepaper links), not in any toctree.
- There is **no single landing page** that walks the end-to-end chain:
  TLS 1.3-min -> channel binding -> WAMP-Cryptosign2 (oracle-free) ->
  interception-proxy resistance -> `rlink` and application-endpoint hardening.

## Proposed change

1. **Rewrite `docs/Security.rst`** into a real hub page: remove `:orphan:`,
   explain the four-layer defense-in-depth chain, document the
   Twisted-vs-asyncio channel-binding consequence, give the recommended
   hardened posture for both application and `rlink` endpoints, and `:doc:`-
   link every related page.
   - A complete draft is staged for the branch at
     `~/gh-issues/crossbario/crossbar-Security.rst-DRAFT.rst`.
2. **Wire it into the toctree**: add `../Security` to the `Security` caption
   in `docs/administration-guide/index.rst` (lines ~104-108).
3. **Two clarifications in `Cryptosign-Authentication.rst`**:
   - State explicitly that **cryptosign2 runs on both backends**; it is
     specifically the TLS-1.3 `channel_binding: "required"` policy that needs
     Twisted today (asyncio cannot compute `tls-exporter`). The current text
     is correct but invites the misread that cryptosign2 itself is
     Twisted-only.
   - Add a short **rationale** for the TLS-1.3-only default (AEAD suites,
     forward secrecy, dropping legacy renegotiation/downgrade footguns),
     rather than stating it only as a fact.

## Adversarial-validation section (needs input)

The hub draft includes an **"Adversarial validation (AI Gladiators)"**
section describing red-blue autonomous AI-agent pentesting of cryptosign2.
**The wording is a placeholder pending confirmation**: the AI-Gladiators
competition design is private, so only text explicitly cleared as
public-safe may ship on this page. The draft currently keeps the specifics
in a non-rendered RST comment plus one generic `.. note::`. Finalize this
section before publishing.

## Acceptance criteria

- [ ] `docs/Security.rst` is a hub page (not an orphan) and builds clean
      (no Sphinx warnings, all `:doc:` refs resolve).
- [ ] Reachable from `administration-guide/index.rst`.
- [ ] `Cryptosign-Authentication.rst` carries the two clarifications above.
- [ ] AI-Gladiators section wording confirmed public-safe (or omitted).

## References

- `wamp-proto#585` (WAMP-Cryptosign signing-oracle), advisory GHSA-c6c2
- RFC 9266 (tls-exporter, TLS 1.3), RFC 5929 (tls-unique, TLS <= 1.2)
- Sibling autobahn docs issue (cryptosign2 + TLS channel binding on the
  client-library side)

---

Note: This work was completed with AI assistance (Claude Code).

---

## Comments at freeze (0)

