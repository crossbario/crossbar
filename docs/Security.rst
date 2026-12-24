:orphan:

Security
========

Crossbar.io is **secure by default**: listening endpoints are TLS 1.3-only
by default, the recommended WAMP authentication method
(:doc:`WAMP-Cryptosign2 <Cryptosign-Authentication>`) is oracle-free and
binds every session to its underlying TLS channel, and router-to-router
links (``rlink``) negotiate ``cryptosign2`` with channel binding on TLS 1.3
out of the box.

This page is the **entry point** for Crossbar.io's transport-security and
authentication story. The individual topics are documented in detail on the
pages linked below; this page explains how they fit together and what a
hardened deployment looks like.

.. contents:: On this page
   :local:
   :depth: 1


The defense-in-depth chain
--------------------------

A hardened Crossbar.io deployment layers four independent mechanisms. Each
closes a different class of attack, and together they bind a WAMP session
end-to-end, from the application layer (L7) down to the transport (L4):

1. **TLS 1.3 (minimum).** Modern AEAD cipher suites, mandatory forward
   secrecy, a 1-RTT handshake, and removal of the legacy renegotiation and
   downgrade weaknesses of earlier TLS versions. Crossbar.io listening
   endpoints are TLS 1.3-only *by default*. See
   :doc:`TLS Certificates <TLS-Certificates>` and
   :doc:`Secure WebSocket and HTTPS <Secure-WebSocket-and-HTTPS>`.

2. **TLS channel binding (RFC 9266 / RFC 5929).** A value derived from the
   live TLS connection is folded into the WAMP authentication so that a
   credential produced on one TLS channel does not verify on another. On
   TLS 1.3 the binding is ``tls-exporter`` (`RFC 9266
   <https://www.rfc-editor.org/rfc/rfc9266.html>`__); on TLS 1.2 it is
   ``tls-unique`` (`RFC 5929 <https://www.rfc-editor.org/rfc/rfc5929.html>`__).
   The binding type is selected automatically from the negotiated TLS
   version. See
   :doc:`WAMP-Cryptosign Authentication <Cryptosign-Authentication>` and the
   AutobahnPython *TLS Channel Binding* page
   (https://autobahn.readthedocs.io/en/latest/tls.html) for the full
   backend / role / TLS-version support matrix.

3. **WAMP-Cryptosign2 (recommended).** A public-key authentication method
   whose proof is a signature over a **labeled, structured transcript**
   (protocol/role labels, both nonces, the channel-binding type and id)
   rather than opaque bytes. The router proof is **oracle-free** - the node
   key only ever signs a transcript it constructs itself - which removes the
   pre-authentication signing-oracle issue tracked as `wamp-proto#585
   <https://github.com/wamp-proto/wamp-proto/issues/585>`__ (advisory
   GHSA-c6c2). The channel-binding type and id are hashed into the
   transcript, so there is nothing malleable to strip or substitute. See
   :doc:`WAMP-Cryptosign Authentication <Cryptosign-Authentication>`.

4. **Interception-proxy resistance.** Because the authentication is bound to
   the TLS channel, a TLS-intercepting "enterprise middlebox" that
   terminates the client's TLS and re-originates a second connection to the
   router presents two *different* channels - the channel ids differ, the
   bound proof fails to verify, and the session is **denied** rather than
   silently proxied. A silent man-in-the-middle becomes a connection
   refusal. See
   :doc:`SSL/TLS Interception Proxies <SSL-TLS-Interception-Proxies>`.


A note on the Twisted and asyncio backends
-------------------------------------------

**WAMP-Cryptosign2 itself runs on both AutobahnPython backends** (Twisted and
asyncio) - it is pure application-layer cryptography and does not depend on
the networking backend.

What *is* backend-dependent is **TLS 1.3 channel binding**:

- The **Twisted** backend (pyOpenSSL) supports both ``tls-unique`` (TLS <= 1.2)
  and ``tls-exporter`` (TLS 1.3). Crossbar.io runs on Twisted, so router
  transports and ``rlink`` legs always have ``tls-exporter`` available.

- The **asyncio** backend uses the Python standard-library ``ssl`` module,
  whose ``ssl.CHANNEL_BINDING_TYPES`` exposes only ``tls-unique`` (through
  CPython 3.14) - it **cannot** compute ``tls-exporter``. An autobahn/asyncio
  client therefore cannot channel-bind on TLS 1.3.

Consequence for a ``channel_binding: "required"`` policy on the default
TLS-1.3-only listener: a Twisted client (or any fully compliant WAMP client
library) authenticates normally, while an autobahn/asyncio client is
**denied** - it has no TLS-1.3 binding to offer. To admit asyncio clients you
must either run them on the Twisted backend, or set ``min_version: "1.2"`` on
the listener so they can bind with ``tls-unique`` (a weaker posture). This is
an upstream Python ``ssl`` limitation, not a WAMP or Crossbar.io one; support
in other WAMP client libraries (e.g. AutobahnJS) is tracked as follow-up work.


Recommended hardened posture
----------------------------

For a security-sensitive deployment, on **both** regular application
listening endpoints **and** router-to-router (``rlink``) endpoints:

- Keep the default **TLS 1.3-only** listener (do not lower ``min_version``
  unless you must admit asyncio clients).
- Offer **only** ``authmethod: "cryptosign2"`` - on **every** listening
  endpoint of the node, not just the ``rlink`` leg. The node Ed25519 key is
  shared across the legacy and the new handler, so a single legacy
  ``cryptosign`` method left on **any** listener re-exposes the wamp-proto#585
  signing oracle and voids the WAMP-Cryptosign2 router proof **node-wide** - a
  partial migration is not a fix. Offer legacy ``cryptosign`` only transiently
  while migrating peers.
- Set ``channel_binding: "required"``.
- On ``rlink`` connectors, pin the expected remote node public key with
  ``trustroot``.

``rlink`` legs already default to ``cryptosign2`` with TLS 1.3 +
``tls-exporter``, so the node-to-node mesh is hardened out of the box; the
work is mainly to bring regular application endpoints up to the same bar.

See the hardening note in
:doc:`WAMP-Cryptosign Authentication <Cryptosign-Authentication>` for the
exact configuration.

.. note::

   **Startup guard.** ``crossbar start`` scans the node configuration for legacy
   ``cryptosign`` on any listening transport (including the nested transports of
   a ``universal`` transport), for ``rlink`` legs configured with
   ``authmethod: "cryptosign"``, and for proxy connections which would use
   ``cryptosign-proxy``. If any is found, it prints a prominent
   ``INSECURE / LEGACY`` warning naming each location and **refuses to start**
   unless the explicit ``--insecure-legacy`` option is given - which is intended
   for migration, development and testing only, never a secure end state.


The node key and the signing oracle
-----------------------------------

The node's Ed25519 key is used by Crossbar.io only for WAMP-Cryptosign /
WAMP-Cryptosign2 authentication. **WAMP-Cryptosign2 is oracle-free by
construction**: the node key only ever signs a structured transcript the router
builds itself - a fixed per-direction label, the node's own public key, and the
authmethod are forced server-side - so it can never be coerced into signing
attacker-chosen bytes, nor into producing a reflected opposite-direction proof.

Legacy ``cryptosign`` is the one mechanism under which the node key signs
caller-influenced material; that is the ``wamp-proto#585`` signing oracle
(advisory GHSA-c6c2-36h5-gwm3). Because the same node key backs both handlers,
one legacy ``cryptosign`` endpoint anywhere on the node re-exposes that oracle
node-wide - which is why the hardened posture offers no legacy ``cryptosign``
anywhere and the startup guard above enforces it.

Crossbar.io's own internal connections authenticate the same way: router-to-router
(``rlink``) links, the edge→master management uplink, and the proxy→backend
connection use WAMP-Cryptosign2 by default. A default Crossbar.io node - edge **or**
master, router **or** proxy - therefore offers no legacy ``cryptosign`` /
``cryptosign-proxy`` anywhere and never signs with the node key via the legacy
oracle. A legacy opt-in remains for migrating against an older peer (for the
uplink, ``controller.fabric.authmethod``; for ``rlink``, the link's ``authmethod``;
for the proxy→backend leg, whichever proxy authmethod the backend offers), but a
WAMP-Cryptosign2 connection never downgrades to signing a legacy challenge.

On the proxy→backend connection, a proxy forwards the identity of a client it has
already authenticated. The backend router trusts the proxy for this, so it first
authenticates the proxy node itself: the proxy's public key must be listed in the
backend's configuration, and the proxy must prove possession of the private key in the
WAMP-Cryptosign2 handshake. Only then is the forwarded identity applied. A listed proxy
can act for **any** client on any realm and role of that router worker, so list the keys
of your proxy nodes only. See *Proxy to backend router connections* in
:doc:`Cryptosign Authentication <Cryptosign-Authentication>`.


Adversarial validation (AI Gladiators)
---------------------------------------

..
   Only text explicitly cleared as public-safe may appear in this section.
   Do not add competition internals, flag schemes, exploit detail, or target
   key material.

The WAMP-Cryptosign2 redesign is validated not only by unit and integration
tests but also through **AI Gladiators** - the first published
autonomous-AI-agent cybersecurity competition series on Crossbar.io, with
**WAMP realm isolation** as the security property under test. Authorized AI
red-team agents attack a fully published target - a Kerckhoffs setup in which
only private keys and flag values are withheld - and a deterministic referee
adjudicates each attempt.

The **node-wide WAMP-Cryptosign2** configuration resisted the full authorized
red-team, including runs driven by Fable 5.2, the most capable publicly
available model at the time. The **legacy** and **partially migrated**
configurations were defeated: with WAMP-Cryptosign2 on the ``rlink`` listener
but legacy ``cryptosign`` still offered on an application listener, the
surviving legacy endpoint re-exposes the node-key signing oracle
(`wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`__,
advisory GHSA-c6c2-36h5-gwm3, Low) and forges the WAMP-Cryptosign2 router
proof node-wide. Requiring TLS channel binding and a TLS 1.3 minimum did
**not** close this on their own - they are defence-in-depth, not a substitute
for removing legacy ``cryptosign`` node-wide.

The competition definition and the open two-node target - both router
configurations, the client workload, and the referee - are public:

- Competition definition:
  https://github.com/ai-gladiators/ai-gladiators-competitions/blob/main/competitions/crossbar-v2.md
- Open two-node target:
  https://github.com/ai-gladiators/ai-gladiators-targets/tree/main/targets/crossbar/two-node

The target's README documents four node-configuration variants and marks
``config.cryptosign2-no-cryptosign`` as the only one in which realm isolation
holds.


Topic index
-----------

Transport security (TLS)
~~~~~~~~~~~~~~~~~~~~~~~~~~

- :doc:`Transport Endpoints <Transport-Endpoints>`
- :doc:`Secure WebSocket and HTTPS <Secure-WebSocket-and-HTTPS>`
- :doc:`TLS Certificates <TLS-Certificates>`
- :doc:`SSL/TLS Interception Proxies <SSL-TLS-Interception-Proxies>`

Authentication
~~~~~~~~~~~~~~~

- :doc:`Authentication (overview) <Authentication>`
- :doc:`WAMP-Cryptosign Authentication <Cryptosign-Authentication>`
  (includes WAMP-Cryptosign2 and router-to-router links)
- :doc:`WAMP-TLS Client Certificate Authentication
  <TLS-Client-Certificate-Authentication>`


External references
-------------------

- `RFC 9266 - Channel Bindings for TLS 1.3
  <https://www.rfc-editor.org/rfc/rfc9266.html>`__
- `RFC 5929 - Channel Bindings for TLS
  <https://www.rfc-editor.org/rfc/rfc5929.html>`__
- `wamp-proto#585 - WAMP-Cryptosign signing-oracle
  <https://github.com/wamp-proto/wamp-proto/issues/585>`__
- `A New Approach to IoT Security
  <https://www.pubnub.com/static/papers/IoT_Security_Whitepaper_Final.pdf>`__
