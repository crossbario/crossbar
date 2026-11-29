:orphan:


SSL/TLS Interception Proxies
============================

TLS/SSL Interception Proxies sit between browsers and Web/WebSocket
servers, unwrapping a secure TLS connection to look inside the payload
of the traffic. Here is an
`introduction <http://www.secureworks.com/cyber-threat-intelligence/threats/transitive-trust/>`__.

Interception proxies are usually operating transparently to the user,
impersonating target sites and servers to do their content inspection
thing. They are one class of devices that in the context of WebSocket
are called *intermedaries*.

Products
--------

Barracuda Web Filter
~~~~~~~~~~~~~~~~~~~~

According to a Barracuda sales engineer (2014/07/08), the `Barracuda Web
Filter <https://www.barracuda.com/products/webfilter>`__ does **NOT**
support WebSocket. Hence, WAMP-over-WebSocket will not work.

It is unclear whether the appliance allows to exclude (via
configuration) certain target URLs from interception, and if doing so
would make WebSocket work on such configured target addresses.

It is unclear whether WAMP-over-HTTP/longpoll would work for that
appliance (precisely, whether the appliance would allow long standing
HTTP/POST requests to persist and immediately forward data sent
downstream).


Authentication through an interception proxy
--------------------------------------------

A TLS-intercepting proxy **terminates** the client's TLS connection (presenting
its own certificate, which the client must trust) and **re-originates a
separate** TLS connection to the router. The client and the router therefore
never share a single TLS channel: the proxy is in the clear in the middle.

How Crossbar.io authentication behaves on such a path depends on whether the
credential is tied to the TLS channel. The behavior below is characterized
end-to-end by the authentication test matrix (`#2371
<https://github.com/crossbario/crossbar/issues/2371>`__), in which each cell is
a real router and a real `autobahn <https://github.com/crossbario/autobahn-python>`__
client, reached directly, through an in-process TLS-intercepting proxy, or
through a plain-TCP relay (see
``test/functests/cbtests/test_cb_auth_matrix.py``).

.. list-table::
   :header-rows: 1
   :widths: 34 22 22 22

   * - Authentication
     - Direct
     - Intercepting proxy
     - Plain relay
   * - WAMP-Cryptosign, **no** channel binding
     - succeeds
     - **succeeds** (nothing is bound to the channel)
     - succeeds
   * - WAMP-Cryptosign, channel binding requested
     - succeeds (``tls-exporter`` on TLS 1.3)
     - **denied** (channel IDs differ)
     - n/a (no TLS)
   * - WAMP-TLS (client certificate)
     - succeeds
     - **denied** (router never sees the client cert)
     - n/a (no TLS)

The security-relevant results:

- **Channel-bound WAMP-Cryptosign detects the proxy.** The client folds the
  client\<->proxy channel ID into its signature; the router expects the
  proxy\<->router channel ID. The two differ, the signed message is not what the
  router expects, and the session is denied (``message signed is bogus``). This
  is exactly how a client detects a terminating intermediary - see
  :doc:`Cryptosign Authentication <Cryptosign-Authentication>`.

- **WAMP-TLS client certificates cannot traverse the proxy.** The proxy's
  back-side TLS connection to the router carries no client certificate (or the
  proxy's own), so a router whose ``tls`` listener requires a client certificate
  refuses the handshake. The client's certificate is never presented to the
  router.

- **Unbound WAMP-Cryptosign is, by design, NOT proxy-detecting.** Without
  channel binding there is nothing tied to the TLS channel, so terminating and
  re-originating the TLS is invisible to the authentication. Use channel binding
  (and make it ``"required"``) when proxy detection matters.


Resolved edge cases (normative behavior)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Two cases the issue left to define are fixed by Crossbar.io as follows, and are
locked in by the test matrix:

- **WAMP-Cryptosign, channel binding requested, over a connection with no TLS
  channel (plain TCP).** The session is **denied**, identically whether the
  router's ``channel_binding`` policy is ``"optional"`` or ``"required"``: a
  request for channel binding cannot be honoured without a TLS channel to bind
  to, so Crossbar.io **fails closed** (deny ``... the transport has no TLS
  channel ID``) rather than silently falling back to an unbound session.

- **A router accepting a client certificate "forwarded" by a proxy.** **Not
  supported.** A proxy can only present *its own* certificate on its back-side
  TLS connection, so the router authenticates the **proxy** (as whatever
  principal that certificate maps to), not the original client. There is no
  mechanism to forward the client's TLS identity through the proxy to the
  router.


Replay resistance (WAMP-Cryptosign)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Capturing a client's ``AUTHENTICATE`` signature - whether off the wire of an
unbound connection or from a proxy in the middle - does not let it be replayed.
The router issues a **fresh random challenge** on every authentication, and the
signature is computed over that challenge. Replaying a signature from an earlier
session is refused, because the message the router recovers from it no longer
matches the new challenge (deny ``message signed is bogus``). This holds
independently of TLS (it is a property of the fresh challenge, not of the
transport).
