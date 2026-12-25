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

Crossbar.io listening endpoints are **TLS 1.3 only by default** - for the
modern AEAD cipher suites, mandatory forward secrecy, 1-RTT handshake, and
removal of the legacy renegotiation and downgrade weaknesses of earlier TLS
versions - so the default binding is ``tls-exporter``.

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


WAMP-Cryptosign2 (recommended)
------------------------------

**WAMP-Cryptosign2** (authmethod ``cryptosign2``, and ``cryptosign2-proxy``
behind a proxy) is the successor to the legacy ``cryptosign`` method and is the
**recommended** mechanism for new deployments. It closes
`wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`__ /
``GHSA-c6c2-36h5-gwm3`` structurally rather than merely raising the bar:

- each party Ed25519-signs a domain-separated SHA-256 hash of a co-determined,
  length-prefixed **transcript** (per-direction label, both public keys, both
  nonces, and the channel-binding type/id) instead of opaque bytes;
- the client contributes a **mandatory** 32-byte nonce, so the router's own
  signing step cannot be replayed;
- the router proof is **oracle-free**: the node key only ever signs a transcript
  the router co-determines under its own role label, never client-chosen bytes -
  removing the signing oracle behind wamp-proto#585;
- the channel-binding type and id are hashed into the transcript (no malleable
  ``challenge XOR channel_id``).

Configuration is the same shape as ``cryptosign`` - under a transport's ``auth``
key, use ``"cryptosign2"`` with ``"type": "static"`` and a ``"principals"`` map
of ``authorized_keys`` (or a dynamic authenticator). Channel binding is optional
and promotable to ``channel_binding: "required"`` exactly as above. cryptosign2
requires **autobahn >= 26.12.1** on both ends.

**Backend note.** WAMP-Cryptosign2 itself runs on *both* AutobahnPython
backends (Twisted and asyncio) - it is application-layer cryptography and does
not depend on the networking backend. The backend only matters for *TLS 1.3
channel binding* (see *Binding type and TLS version* above): an
autobahn/asyncio client cannot compute ``tls-exporter`` (a Python stdlib
``ssl`` limitation), so under ``channel_binding: "required"`` on the default
TLS-1.3 listener an asyncio client is denied and must use the Twisted backend
(or TLS 1.2 + ``tls-unique``). cryptosign2 *without* required channel binding
works on either backend.

.. admonition:: Legacy ``cryptosign`` in a listener is migration-only

    A listener (router transport) should offer ``cryptosign2``. Keeping legacy
    ``cryptosign`` on a listener is **not recommended** and is supported only to
    migrate existing peers: it still carries the wamp-proto#585 signing-oracle
    exposure described above. Offer ``cryptosign`` on a listener only for as long
    as a migration needs it, and prefer ``cryptosign2`` everywhere else.

Proxy to backend router connections
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

A proxy worker which connects to a backend router worker over TCP authenticates with
``cryptosign2-proxy``, using the key of its node. The listening transport of the router
worker must list the public keys (``key.pub``) of all proxy nodes that may connect:

.. code-block:: json

    "auth": {
        "cryptosign2-proxy": {
            "type": "static",
            "principals": {
                "proxy1": {
                    "authorized_keys": ["<public key of the proxy node>"]
                }
            }
        }
    }

and the connection of the proxy worker is configured with:

.. code-block:: json

    "auth": {
        "cryptosign2-proxy": {
            "type": "static"
        }
    }

The proxy is identified by its public key; the name of the principal is only a label.
A listed proxy is trusted to forward the identity (realm, authid and authrole) of the
clients it has authenticated.

On the same host, a proxy worker can instead connect over a Unix domain socket with
``anonymous-proxy``. This does not authenticate the proxy: whoever can open the socket file can
choose the identity of a client. It is therefore refused on all other endpoints, such as TCP.

The handshake authenticates the proxy, but it does not encrypt the connection. Between
hosts, use TLS and set ``"channel_binding": "required"`` in **both** places above, which
binds the authentication to the TLS connection.

Legacy ``cryptosign-proxy`` remains available for migration only, and requires
``--insecure-legacy`` on both nodes. The backend authenticates the proxy node before it
applies the forwarded identity here as well. The name of the principal must be the node
ID of the proxy, and the realm and role of the principal must exist on the router worker.
A proxy from a release before 26.12.1 cannot answer the challenge: upgrade the proxy nodes
first, then the backend nodes, and then switch both to ``cryptosign2-proxy``.

Router-to-router links (rlink)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The connecting leg of a router-to-router link (``rlink``)
authenticates with ``cryptosign2`` by **default** (secure by default), and the
accepting node's rlink transport should be configured with ``auth:
{"cryptosign2": ...}``. Two per-link options are available in the rlink
configuration:

- ``authmethod`` - defaults to ``"cryptosign2"``; set it to ``"cryptosign"`` as
  an explicit, auditable **migration opt-in** to link to an accepting transport
  that is still on the legacy method. A cryptosign2 link refuses a legacy
  ``cryptosign`` challenge (and vice versa), so a peer cannot silently downgrade
  the link.
- ``trustroot`` - an optional hex-encoded expected remote-router (node) public
  key. When set, the connecting leg verifies the router's proof is from exactly
  that key (ABORT on mismatch); without it, the proof shows possession of *a*
  key, not necessarily the expected one.

The accepting node must assign the role ``rlink`` to the linked nodes. This name is
fixed: only sessions with this role may forward messages for other sessions
(``forward_for``), the messages of all others are rejected. The role is configured in two
places on a router worker:

.. code-block:: json

    {
        "type": "router",
        "realms": [
            {
                "name": "realm1",
                "roles": [
                    {
                        "name": "rlink",
                        "permissions": [
                            {
                                "uri": "",
                                "match": "prefix",
                                "allow": {"call": true, "register": true, "publish": true, "subscribe": true},
                                "disclose": {"caller": true, "publisher": true}
                            }
                        ]
                    }
                ]
            }
        ],
        "transports": [
            {
                "type": "rawsocket",
                "endpoint": {"type": "tcp", "port": 8090},
                "auth": {
                    "cryptosign2": {
                        "type": "static",
                        "principals": {
                            "node2": {
                                "realm": "realm1",
                                "role": "rlink",
                                "authorized_keys": ["<public key of node2>"]
                            }
                        }
                    }
                }
            }
        ]
    }

A node with the role ``rlink`` anywhere else in its configuration does not start, e.g. for
another authentication method, a component or a proxy worker. A dynamic authenticator cannot
assign it either. A linked node is trusted to name the client a message comes from: only list
the keys of nodes you trust this far, and limit the ``permissions`` to the URIs they need.

Links always receive the identity of the originating client, which they need to forward a
message. ``disclose`` controls what the client that finally receives a call or event gets to
see. On its node the message arrives from the link, hence the setting for the role ``rlink``
applies there, also if the node of the originating client does not disclose it: use the same
setting on all nodes. This includes nodes which only open links, but do not accept any: if the
realm has no role ``rlink``, the identity is disclosed. The other ``permissions`` of the role only
limit the links a node accepts, not the ones it opens itself. With ``disclose`` on, the client receives in ``forward_for`` also the
sessions of the links the message has passed, that is parts of the topology of your nodes. A
future release may add a separate option for this.

The caller of a procedure on another node receives the error of the procedure, or of the router
there, unchanged. In addition, ``wamp.error.network_failure`` says that the link was lost during
the call: the procedure may or may not have been executed, so only repeat calls for which that is
safe. This is different from ``wamp.error.canceled``, which the caller receives if the call was
canceled, or if the callee itself has disconnected during the call.
