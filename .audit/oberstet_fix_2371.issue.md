Issue:    crossbario/crossbar#2371
Title:    Test matrix: TLS client-certificate and WAMP-Cryptosign authentication x TLS with and without channel binding x direct and through a TLS-intercepting proxy
URL:      https://github.com/crossbario/crossbar/issues/2371
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-10-25T01:48:06Z
Comments: 0
Frozen:   2026-11-28T19:48:23Z by `just new-branch`
SHA-256:  22f3e0f13101f31a9c2f8bc699d9f7ab08af84d689f76eb09e717a9d30e6f0eb (of everything below the line)

---


## Why

Crossbar.io supports two authentication methods that are tied to the transport in different ways:

- **TLS client-certificate authentication** (`tls`): the router authenticates the certificate the client presented in the TLS handshake.
- **WAMP-Cryptosign** (`cryptosign`): the client signs a router challenge with its Ed25519 key. If the client requests channel binding (`channel_binding: "tls-unique"` in its authentication details), the router XORs the challenge with its own connection's channel id (`src/crossbar/router/auth/cryptosign.py`, `_compute_challenge`), so the signature is valid only on the TLS connection the router itself terminates.

How each behaves when a TLS-intercepting proxy sits between client and router is a property users rely on, in both directions: in corporate networks, where such proxies are common and a login is expected to work through them, and wherever a client wants to detect one. None of these combinations is covered by a test today. Recent work on the code paths involved (crossbario/autobahn-python#2014, certificate extraction with pyOpenSSL 26.x; pypy/pypy#5676, the `tls-unique` value on PyPy) shows they can break unnoticed.

## Change

An integration test matrix under `test/functests/`, each cell a real router and a real client, with a TLS-intercepting proxy (for example mitmproxy, with its CA trusted by the client) in the proxy column.

**Authentication × transport × path:**

| Authentication | Transport | Direct | Through a TLS-intercepting proxy |
| :-- | :-- | :-- | :-- |
| TLS client certificate | TLS 1.3 | succeeds | **fails**: the router does not see the client's certificate |
| WAMP-Cryptosign | TLS 1.3, no channel binding | succeeds | succeeds |
| WAMP-Cryptosign | TLS 1.3, channel binding requested | succeeds | **fails**: client and router hold different TLS connections |
| WAMP-Cryptosign | no TLS | succeeds | succeeds (a plain relay sees everything) |

Two more cells with an expected outcome to define:

- **WAMP-Cryptosign, channel binding requested, no TLS:** the expected behaviour is to be specified and then tested (authentication refused, or a clear error).
- **A router configuration that accepts a client's certificate presented by a proxy** (the proxy holding a certificate of its own, the client's identity forwarded): whether this is supported at all, and if so what it authenticates.

**Implementations, for every cell:**

- the router on Twisted;
- clients: autobahn-python on Twisted and on asyncio, on CPython and on PyPy;
- later, autobahn-js.

**Replay:** one more test records a successful WAMP-Cryptosign authentication and replays it; the replay is refused (every challenge is fresh).

## Done when

- The matrix runs in CI; each cell asserts its expected outcome, and a cell whose expected outcome fails names the cell in the failure.
- The two cells marked "to define" have a documented expected outcome and a test.
- `docs/SSL-TLS-Interception-Proxies.rst` (today a 2014 note on WebSocket support in proxy products) gains a section on authentication through an intercepting proxy, citing the tests; `docs/Cryptosign-Authentication.rst` and `docs/TLS-Client-Certificate-Authentication.rst` link it.

Note: This issue was drafted with AI assistance (Claude Code).

---

## Comments at freeze (0)

