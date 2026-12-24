Issue:    crossbario/crossbar#2465
Title:    cryptosign2-proxy: run the WAMP-Cryptosign2 handshake on the proxy->backend connection
URL:      https://github.com/crossbario/crossbar/issues/2465
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-23T14:37:14Z
Comments: 0
Frozen:   2026-12-23T19:56:05Z by `just new-branch`
SHA-256:  8d6501c958e52fcae34dd5c3b938ec7c04cd2fda9d4f7b6b3f55fcbd5ed7bb7e (of everything below the line)

---


## Summary

The backend side of the new ``cryptosign2-proxy`` authmethod does not yet run the
WAMP-Cryptosign2 handshake with the connecting proxy. It has to: the backend must verify
that the peer is an authorized proxy node before it applies the client identity the proxy
forwards. The connecting side also cannot answer such a challenge yet.

``cryptosign2-proxy`` is new in 26.12.1 and is in no release on PyPI.

**26.12.1 release blocker for crossbar.** The other packages of the train are not affected.

## Scope

1. **Backend handler** (``router/auth/cryptosign.py``, ``PendingAuthCryptosign2Proxy``):
   - require the proxy's ``pubkey`` and 32-byte ``nonce``, and resolve the public key
     against the configured ``principals``; deny when it is missing or not listed
   - return a cryptosign2 ``CHALLENGE`` (router proof through ``crossbar.sign_cryptosign2``)
   - verify the client proof in ``authenticate()``, and only then assign the forwarded
     ``proxy_realm`` / ``proxy_authid`` / ``proxy_authrole``
   - honour ``channel_binding: "required"`` as ``cryptosign2`` does
2. **Connecting side** (``worker/proxy.py``):
   - ``make_backend_connection()``: send the authenticator's ``nonce`` in ``HELLO.authextra``
     (the explicit ``join()`` does not include it)
   - ``ProxyBackendSession.onChallenge``: drop the ``cryptosign2-proxy`` -> ``cryptosign2``
     mapping; autobahn dispatches on the registered name, so the mapping raises
     ``RuntimeError``
   - ``make_service_session()``: verify it against the challenging backend
   - remove the unused ``AuthenticatorSession`` class
3. **Configuration**: require ``principals`` for ``cryptosign2-proxy`` on a listening
   transport, with a clear configuration error. Check that the configurations generated in
   ``master/arealm/arealm.py`` work with the handshake.
4. **Tests**:
   - unit: missing, unlisted and unproven keys are denied; a tampered proof is denied; the
     forwarded identity is assigned only after a valid proof. This replaces the current
     acceptance test, which expects no challenge.
   - functional: client -> proxy -> backend over **TCP** with ``cryptosign2-proxy``, plus a
     proxy whose key is not listed. No functional test covers this path today.
5. **Docs**: correct the #2458 changelog entry (it says the connection is accepted without
   a challenge) and review the proxy statement in ``Security.rst``.

## Notes

- No autobahn change is needed: ``AuthCryptoSign2Proxy`` already answers a
  ``cryptosign2-proxy`` challenge.
- With the handshake in place the node key does sign on this connection, but only the
  structured, labeled cryptosign2 transcript.

## References

- #2458 (proxy->backend migration), #2431 (cryptosign2 handler), #2454 (start gate)

---

_Note: This issue was drafted with AI assistance (Claude Code)._

---

## Comments at freeze (0)

