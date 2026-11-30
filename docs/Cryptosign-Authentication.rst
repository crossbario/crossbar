:orphan:

Cryptosign Authentication
=========================

WAMP-Cryptosign is a WAMP-level authentication mechanism which uses
Curve25519-based cryptography - Ed25519 private signing keys.

It allows authentication from both sides (client-router and
router-client) to prevent MITM attacks.

Like TLS, it is a public-key authentication mechanism.

Unlike TLS, it does not rely on the broken CA infrastructure.

Additionally, the curve used was generated outside of the NIST standards
process, so the likelihood of a nation-state backdoor is much lower.
(The specification of this curve for use in TLS is currently underway.)

And, last but not least, high-quality and performant implementations of
the curve are available with the `NaCl
libraries <https://nacl.cr.yp.to/>`__.

    Note: Cryptosign is currently available when using Autobahn\|Python
    and Autobahn\|JS. Other WAMP client libraries may have implemented
    it, so check with the respective documentation.

    Note: Cryptosign is currently still under active development, so
    some features may be missing or not be stable yet.

We provide examples of using Cryptosign for `static
configuration <https://github.com/crossbario/crossbar-examples/tree/master/authentication/cryptosign/>`__.


Cryptosign Configuration
------------------------

Inside of a transport's `"auth"` key a dict contains options for
Cryptosign configuration. You must specify `"type"` as either
`"static"` or `"dynamic"`.

Using `"static"` configuration, you add a `"principals"` dict that
maps usernames to details:

+-----------------+-----------------------------------------------------------------------------------------------------------------------+
| Option          | Description                                                                                                           |
+=================+=======================================================================================================================+
| realm           | the realm to assign this user (required)                                                                              |
+-----------------+-----------------------------------------------------------------------------------------------------------------------+
| role            | the role to assign this user (required)                                                                               |
+-----------------+-----------------------------------------------------------------------------------------------------------------------+
| authorized_keys | a list of strings of valid public-keys for this user (each key encoded in ASCII hex)                                  |
+-----------------+-----------------------------------------------------------------------------------------------------------------------+

Here is an example configuration using static credentials taken from `this fully-worked example <https://github.com/crossbario/crossbar-examples/tree/master/authentication/cryptosign/>`_::

    ...
    "auth": {
        "cryptosign": {
            "type": "static",
            "principals": {
               "client01@example.com": {
                  "realm": "devices",
                  "role": "device",
                  "authorized_keys": [
                     "545efb0a2192db8d43f118e9bf9aee081466e1ef36c708b96ee6f62dddad9122"
                  ]
               },
               "client02@example.com": {
                  "realm": "devices",
                  "role": "device",
                  "authorized_keys": [
                     "9c194391af3bf566fc11a619e8df200ba02efb35b91bdd98b424f20f4163875e",
                     "585df51991780ee8dce4766324058a04ecae429dffd786ee80839c9467468c28"
                  ]
               }
            }
        }
    }
    ...


Channel Binding
---------------

WAMP-Cryptosign can be bound to the underlying TLS channel. When channel
binding is in effect, both sides fold a value derived from the TLS connection
(the "channel ID") into the challenge signature, so a signature made on one
TLS connection does not verify on another. On an authenticated, bound
connection this detects a terminating intermediary - an attacker who
terminates the client's TLS and re-originates a second TLS connection to the
router. For how channel binding, WAMP-TLS client certificates and replay
resistance behave end-to-end through such a proxy, see
:doc:`SSL/TLS Interception Proxies <SSL-TLS-Interception-Proxies>`.

A client requests channel binding in its WAMP-Cryptosign authenticator. On
Crossbar.io you make it mandatory with the ``channel_binding`` option under
``auth.cryptosign``::

    ...
    "auth": {
        "cryptosign": {
            "type": "static",
            "channel_binding": "required",
            "principals": {
               ...
            }
        }
    }
    ...

+-----------------------+-----------------------------------------------------------------------+
| Option                | Description                                                           |
+=======================+=======================================================================+
| ``channel_binding``   | ``"required"`` or ``"optional"`` (default: ``"optional"``).           |
|                       | ``"required"`` denies any session that is not channel bound.          |
+-----------------------+-----------------------------------------------------------------------+


Binding type and TLS version
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The binding type is selected automatically from the negotiated TLS version;
it is never configured explicitly:

- **TLS 1.3** uses ``tls-exporter`` (`RFC 9266
  <https://www.rfc-editor.org/rfc/rfc9266.html>`__): 32 bytes of exported
  keying material, symmetric (client and server derive the same value,
  independent of session resumption).
- **TLS 1.2** uses ``tls-unique`` (`RFC 5929
  <https://www.rfc-editor.org/rfc/rfc5929.html>`__): derived from the first
  TLS Finished message of the handshake.

Crossbar.io listening endpoints are **TLS 1.3 only by default**, so the
default binding is ``tls-exporter``.

**Backend support.** Crossbar.io runs on Twisted (pyOpenSSL) and can bind on
both TLS 1.2 and TLS 1.3. WAMP clients on **autobahn/asyncio** use the Python
standard library ``ssl`` module, which exposes only ``tls-unique`` - such a
client **cannot channel-bind on TLS 1.3**. To channel-bind an asyncio client,
set ``min_version: "1.2"`` on the listening ``endpoint.tls`` (see
:doc:`Transport Endpoints <Transport-Endpoints>`) so the connection can
negotiate TLS 1.2 and use ``tls-unique``. Under ``channel_binding:
"required"`` with the default TLS 1.3, an asyncio client is **denied** because
it cannot produce a binding. Twisted clients - including Crossbar.io
router-to-router links - bind on TLS 1.3 with ``tls-exporter`` and are
unaffected.

Channel binding requires **autobahn >= 26.11.2** on both ends (the version
that produces and consumes ``tls-exporter``).

.. admonition:: Recommended secure configuration (node admins)

    For a hardened deployment, set ``channel_binding: "required"`` under
    ``auth.cryptosign`` **and** keep the default **TLS 1.3-only** listening
    endpoints (do not lower ``min_version`` to ``"1.2"`` unless you must support
    autobahn/asyncio clients, which can only channel-bind on TLS 1.2). This
    binds every WAMP-Cryptosign session to its TLS channel with ``tls-exporter``
    (RFC 9266) and denies any session that is not channel bound. Router-to-router
    links (``rlink``) already require TLS 1.3 and bind with ``tls-exporter``, so
    they are covered by this configuration on both the single-node and the
    router-to-router path.

.. note::

    **Certificate-chain (``trustroots``) authentication is currently disabled.**
    WAMP-Cryptosign on a realm configured with ``trustroots`` (deriving a
    delegate identity from a client-supplied EIP712 certificate chain) fails
    closed and denies, because the chain is not yet cryptographically verified
    (``GHSA-m8p5-v7vp-629p``). Use ``principals`` (static) or a dynamic
    authenticator instead until full chain verification ships. ``principals``
    was never affected.

.. warning::

    **Interoperability break.** A Crossbar.io router on TLS 1.3 uses
    ``tls-exporter``; a peer running an older Crossbar.io or ``autobahn <
    26.11.2`` still uses ``tls-unique`` on the same connection. The two sides
    then derive different channel IDs, the WAMP-Cryptosign signature does not
    verify, and authentication **fails closed** (the session is denied). This
    affects only connections that use WAMP-Cryptosign channel binding,
    including router-to-router links. Upgrade both ends together.

.. note::

    **Defense in depth, not a complete fix for wamp-proto#585.** In
    WAMP-Cryptosign mutual authentication the router signs a client-supplied
    challenge with the node key. Channel binding, together with the 32-byte
    challenge check (Crossbar.io rejects any client ``challenge`` in
    ``HELLO.authextra`` that is not exactly 32 bytes of valid hex), *raises
    the bar* against the pre-authentication signing-oracle issue
    `wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`__,
    but does not by itself close it: the router signs ``challenge XOR
    channel_id`` and the client controls the challenge, so the channel ID
    cancels out of the router-signing direction. Channel binding *is* a strong
    credential-forwarding defense in the client-authentication direction,
    where the challenge is a router-generated random nonce. The full fix is
    the wamp-proto#585 protocol change: signing a hash over a transcript that
    includes a role-specific domain tag and a signer-chosen nonce.
