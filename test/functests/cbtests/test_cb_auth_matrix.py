###############################################################################
#
# Copyright (c) typedef int GmbH. Licensed under EUPLv1.2.
#
###############################################################################

"""
Authentication test matrix (crossbar #2371).

Each cell runs a real router (the ``matrix_crossbar`` fixture) and a real autobahn
client, asserting the expected outcome for an authentication method over a transport,
reached directly or through a TLS-intercepting proxy.

This file covers the cells reached **directly** (no proxy):

WAMP-Cryptosign over TLS 1.3:

- channel binding not requested  -> succeeds
- channel binding requested      -> succeeds (and binds with tls-exporter on TLS 1.3)
- router requires binding, client requests it     -> succeeds
- router requires binding, client does not        -> denied (fail closed)

WAMP-TLS (client certificate) over TLS 1.3:

- client presents its registered certificate      -> succeeds (authrole from the principal)

WAMP-Cryptosign over plain TCP (no TLS):

- channel binding not requested                   -> succeeds (there is nothing to bind to)
- channel binding requested (server "optional")   -> denied: no TLS channel ID (fail closed)
- channel binding requested (server "required")   -> denied: no TLS channel ID (fail closed)

The last two resolve the issue's "to-define" cell (WAMP-Cryptosign, channel binding
requested, no TLS): the outcome is to refuse, identically whether the server makes binding
"optional" or "required", because a request for channel binding cannot be honoured without a
TLS channel to bind to.

And the TLS-intercepting-proxy column (an in-process proxy that terminates the client's TLS
and re-originates a separate TLS connection to the router):

- TLS client certificate through the proxy         -> fails: the router never sees the client's
                                                      certificate (the proxy's back-side TLS has
                                                      none, so the router refuses the handshake)
- WAMP-Cryptosign, no binding, through the proxy    -> succeeds (nothing is bound to the channel)
- WAMP-Cryptosign, binding requested, through proxy -> fails: the client binds to the
                                                      client<->proxy channel, the router expects
                                                      the proxy<->router channel - they differ
- WAMP-Cryptosign, no TLS, through a plain relay     -> succeeds (a plain relay sees everything)

Plus the issue's second "to-define" cell (a router accepting a client certificate presented by
a proxy): not supported - if the proxy presents its own certificate, the router authenticates
the PROXY, not the forwarded client; there is no mechanism to forward the client's identity.

Replay resistance (WAMP-Cryptosign):

- an AUTHENTICATE signature captured from one successful authentication is refused when
  replayed into a second session -> the router issues a fresh random challenge every time, so
  the replayed signature (computed over the earlier challenge) no longer matches.
"""

from __future__ import print_function
from __future__ import absolute_import

from autobahn.twisted.util import sleep
from twisted.internet.defer import (
    Deferred, DeferredList, FirstError, inlineCallbacks, returnValue,
)
from twisted.internet.ssl import CertificateOptions
from OpenSSL import crypto

from ..helpers import (
    cryptosign_matrix_client, tls_cert_matrix_client,
    tls_intercepting_proxy, plain_relay_proxy,
    recording_cryptosign_client, replay_cryptosign_client,
)


MATRIX_TLS_PORT = 6600
MATRIX_TLS_CERT_PORT = 6601
MATRIX_PLAIN_PORT = 6602

# ports the in-process proxies listen on; the client connects to these instead of the router
PROXY_CS_NO_BINDING_PORT = 7600
PROXY_CS_BINDING_PORT = 7603
PROXY_TLS_CERT_PORT = 7601
PROXY_PLAIN_PORT = 7602
PROXY_FORWARD_CERT_PORT = 7604


def _ca_options(certfile):
    """
    A ``CertificateOptions`` that trusts ``certfile`` as the only CA (no hostname
    verification, matching the self-signed certs the fixtures use).
    """
    with open(certfile, 'r') as f:
        cert = crypto.load_certificate(crypto.FILETYPE_PEM, f.read())
    return CertificateOptions(caCerts=[cert])


def _client_cert_options(client_privkey, client_certfile, server_certfile):
    """
    A ``CertificateOptions`` for a WAMP-TLS client: it presents ``client_certfile`` (with
    ``client_privkey``) in the handshake and trusts ``server_certfile`` as the only CA (no
    hostname verification, matching the self-signed certs the fixtures use).
    """
    with open(client_privkey, 'r') as f:
        key = crypto.load_privatekey(crypto.FILETYPE_PEM, f.read())
    with open(client_certfile, 'r') as f:
        cert = crypto.load_certificate(crypto.FILETYPE_PEM, f.read())
    with open(server_certfile, 'r') as f:
        ca = crypto.load_certificate(crypto.FILETYPE_PEM, f.read())
    return CertificateOptions(privateKey=key, certificate=cert, caCerts=[ca])


def _server_cert_options(privkey, certfile):
    """
    A server-side ``CertificateOptions`` presenting ``certfile`` (with ``privkey``) and NOT
    requesting a client certificate - used for the intercepting proxy's front (listening) side.
    """
    with open(privkey, 'r') as f:
        key = crypto.load_privatekey(crypto.FILETYPE_PEM, f.read())
    with open(certfile, 'r') as f:
        cert = crypto.load_certificate(crypto.FILETYPE_PEM, f.read())
    return CertificateOptions(privateKey=key, certificate=cert)


@inlineCallbacks
def _stop_port(port):
    """Stop a listening port (from the proxy helpers), tolerating a None/failed listen."""
    if port is not None:
        yield port.stopListening()


@inlineCallbacks
def _safe_stop(comp):
    """
    Stop a Component, tolerating one that has already stopped itself (e.g. after a denied
    authentication), which otherwise raises inside ``Component.stop()``.
    """
    try:
        yield comp.stop()
    except Exception:
        pass


@inlineCallbacks
def _await_join(done, timeout=30):
    """
    Wait up to ``timeout`` seconds for ``done`` (from ``cryptosign_matrix_client``) to fire.
    Returns ``(session, details)`` on join; raises the underlying error if the client was
    denied / disconnected, or ``RuntimeError`` on timeout.
    """
    timeout_d = sleep(timeout)
    try:
        res = yield DeferredList(
            [done, timeout_d], fireOnOneCallback=True, fireOnOneErrback=True,
        )
    except FirstError as fe:
        fe.subFailure.raiseException()
    if timeout_d.called:
        raise RuntimeError("timed out waiting for the client to authenticate")
    returnValue(res[0])


@inlineCallbacks
def test_cryptosign_tls_no_binding_direct(reactor, matrix_crossbar, self_signed_cert):
    """
    WAMP-Cryptosign over TLS 1.3, channel binding NOT requested, directly to the router:
    succeeds.
    """
    (privkey, certfile) = self_signed_cert
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_TLS_PORT, "cs_opt",
        tls=_ca_options(certfile), channel_binding=None,
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
        assert details.authmethod == "cryptosign", details
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_tls_binding_direct(reactor, matrix_crossbar, self_signed_cert):
    """
    WAMP-Cryptosign over TLS 1.3, channel binding requested, directly to the router:
    succeeds, and the client's transport is bound with tls-exporter (TLS 1.3).
    """
    (privkey, certfile) = self_signed_cert
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_TLS_PORT, "cs_opt",
        tls=_ca_options(certfile), channel_binding="tls-exporter",
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
        # the router is TLS 1.3 only, so the binding must be tls-exporter (RFC 9266)
        channel_id = session._transport.transport_details.channel_id or {}
        assert "tls-exporter" in channel_id, channel_id
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_tls_required_binding_direct(reactor, matrix_crossbar, self_signed_cert):
    """
    Router requires channel binding and the client requests it (TLS 1.3): succeeds.
    """
    (privkey, certfile) = self_signed_cert
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_TLS_PORT, "cs_req",
        tls=_ca_options(certfile), channel_binding="tls-exporter",
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_tls_required_no_binding_denied(reactor, matrix_crossbar, self_signed_cert):
    """
    Router requires channel binding but the client does not request it: denied (fail closed).
    """
    (privkey, certfile) = self_signed_cert
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_TLS_PORT, "cs_req",
        tls=_ca_options(certfile), channel_binding=None,
    )
    try:
        yield _await_join(done)
        assert False, "expected the router to deny the unbound session"
    except RuntimeError as e:
        assert "timed out" not in str(e), "auth was not denied; it timed out"
        assert "not channel bound" in str(e) or "not_authorized" in str(e), str(e)
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_notls_no_binding_direct(reactor, matrix_crossbar):
    """
    WAMP-Cryptosign over plain TCP (no TLS), channel binding NOT requested, directly to the
    router: succeeds (there is no channel to bind to, and the "optional" path does not require
    one).
    """
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_PLAIN_PORT, "cs_opt",
        tls=None, channel_binding=None,
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
        assert details.authmethod == "cryptosign", details
        # a plain-TCP transport has no TLS channel id
        assert not (session._transport.transport_details.channel_id or {})
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_notls_binding_requested_denied(reactor, matrix_crossbar):
    """
    Cell (a), server "optional": WAMP-Cryptosign over plain TCP with channel binding
    requested is denied - there is no TLS channel ID to bind to (fail closed).
    """
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_PLAIN_PORT, "cs_opt",
        tls=None, channel_binding="tls-exporter",
    )
    try:
        yield _await_join(done)
        assert False, "expected the router to deny the binding request over plain TCP"
    except RuntimeError as e:
        assert "timed out" not in str(e), "auth was not denied; it timed out"
        assert "no TLS channel ID" in str(e) or "not_authorized" in str(e), str(e)
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_cryptosign_notls_required_binding_requested_denied(reactor, matrix_crossbar):
    """
    Cell (a), server "required": identical outcome to the "optional" case - requesting channel
    binding over plain TCP is denied for the same reason (no TLS channel ID), so the server's
    "required" vs "optional" policy makes no difference here.
    """
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", MATRIX_PLAIN_PORT, "cs_req",
        tls=None, channel_binding="tls-exporter",
    )
    try:
        yield _await_join(done)
        assert False, "expected the router to deny the binding request over plain TCP"
    except RuntimeError as e:
        assert "timed out" not in str(e), "auth was not denied; it timed out"
        assert "no TLS channel ID" in str(e) or "not_authorized" in str(e), str(e)
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_tls_client_cert_direct(reactor, matrix_crossbar, self_signed_cert, client_cert):
    """
    WAMP-TLS (client certificate) over TLS 1.3, directly to the router: the client presents
    its registered certificate in the handshake and is authenticated, taking the authrole of
    the matching principal.
    """
    (server_privkey, server_certfile) = self_signed_cert
    (client_privkey, client_certfile, client_sha1) = client_cert
    comp, done = tls_cert_matrix_client(
        reactor, "localhost", MATRIX_TLS_CERT_PORT, "tls_cert",
        tls=_client_cert_options(client_privkey, client_certfile, server_certfile),
    )
    try:
        session, details = yield _await_join(done)
        assert details.authmethod == "tls", details
        assert details.authrole == "authenticated", details
    finally:
        yield _safe_stop(comp)


@inlineCallbacks
def test_tls_client_cert_through_proxy_fails(reactor, matrix_crossbar, self_signed_cert,
                                             client_cert, proxy_cert):
    """
    WAMP-TLS client certificate through a TLS-intercepting proxy: FAILS. The proxy terminates
    the client's TLS and opens a new TLS connection to the router without a client certificate,
    so the router (whose tls_cert listener requires one) never sees the client's certificate.
    """
    (server_privkey, server_certfile) = self_signed_cert
    (client_privkey, client_certfile, client_sha1) = client_cert
    (proxy_privkey, proxy_certfile, proxy_sha1) = proxy_cert
    port = yield tls_intercepting_proxy(
        reactor, PROXY_TLS_CERT_PORT, _server_cert_options(proxy_privkey, proxy_certfile),
        "localhost", MATRIX_TLS_CERT_PORT, _ca_options(server_certfile),
    )
    comp, done = tls_cert_matrix_client(
        reactor, "localhost", PROXY_TLS_CERT_PORT, "tls_cert",
        tls=_client_cert_options(client_privkey, client_certfile, proxy_certfile),
    )
    try:
        yield _await_join(done)
        assert False, "expected WAMP-TLS auth through the intercepting proxy to fail"
    except RuntimeError as e:
        assert "timed out" not in str(e), "auth did not fail; it timed out"
    finally:
        yield _safe_stop(comp)
        yield _stop_port(port)


@inlineCallbacks
def test_cryptosign_no_binding_through_proxy(reactor, matrix_crossbar, self_signed_cert, proxy_cert):
    """
    WAMP-Cryptosign without channel binding through a TLS-intercepting proxy: succeeds - there
    is nothing bound to the TLS channel, so terminating and re-originating the TLS is invisible.
    """
    (server_privkey, server_certfile) = self_signed_cert
    (proxy_privkey, proxy_certfile, proxy_sha1) = proxy_cert
    port = yield tls_intercepting_proxy(
        reactor, PROXY_CS_NO_BINDING_PORT, _server_cert_options(proxy_privkey, proxy_certfile),
        "localhost", MATRIX_TLS_PORT, _ca_options(server_certfile),
    )
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", PROXY_CS_NO_BINDING_PORT, "cs_opt",
        tls=_ca_options(proxy_certfile), channel_binding=None,
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
        assert details.authmethod == "cryptosign", details
    finally:
        yield _safe_stop(comp)
        yield _stop_port(port)


@inlineCallbacks
def test_cryptosign_binding_through_proxy_fails(reactor, matrix_crossbar, self_signed_cert, proxy_cert):
    """
    WAMP-Cryptosign WITH channel binding through a TLS-intercepting proxy: FAILS. The client
    binds its signature to the client<->proxy TLS channel, but the router computes the binding
    over the separate proxy<->router TLS channel; the two differ, so the signed message is not
    what the router expects (this is exactly how a client detects an intercepting proxy).
    """
    (server_privkey, server_certfile) = self_signed_cert
    (proxy_privkey, proxy_certfile, proxy_sha1) = proxy_cert
    port = yield tls_intercepting_proxy(
        reactor, PROXY_CS_BINDING_PORT, _server_cert_options(proxy_privkey, proxy_certfile),
        "localhost", MATRIX_TLS_PORT, _ca_options(server_certfile),
    )
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", PROXY_CS_BINDING_PORT, "cs_opt",
        tls=_ca_options(proxy_certfile), channel_binding="tls-exporter",
    )
    try:
        yield _await_join(done)
        assert False, "expected channel-bound auth through the intercepting proxy to be refused"
    except RuntimeError as e:
        assert "timed out" not in str(e), "auth was not refused; it timed out"
        assert "bogus" in str(e) or "not_authorized" in str(e), str(e)
    finally:
        yield _safe_stop(comp)
        yield _stop_port(port)


@inlineCallbacks
def test_cryptosign_notls_through_plain_relay(reactor, matrix_crossbar):
    """
    WAMP-Cryptosign over plain TCP through a plain relay (nothing to terminate): succeeds - a
    relay that sees everything cannot be detected without a bound credential.
    """
    port = yield plain_relay_proxy(reactor, PROXY_PLAIN_PORT, "localhost", MATRIX_PLAIN_PORT)
    comp, done = cryptosign_matrix_client(
        reactor, "localhost", PROXY_PLAIN_PORT, "cs_opt",
        tls=None, channel_binding=None,
    )
    try:
        session, details = yield _await_join(done)
        assert details.authrole == "authenticated", details
        assert details.authmethod == "cryptosign", details
    finally:
        yield _safe_stop(comp)
        yield _stop_port(port)


@inlineCallbacks
def test_tls_client_cert_proxy_forwards_own_cert(reactor, matrix_crossbar, self_signed_cert, proxy_cert):
    """
    The issue's second "to-define" cell (a router accepting a client certificate presented by a
    proxy): NOT supported. The proxy can only present its OWN certificate on the back side, so
    the router authenticates the PROXY (principal "proxy-forwarded"), not the original client
    (whose identity, "tls-client", is NOT forwarded).
    """
    (server_privkey, server_certfile) = self_signed_cert
    (proxy_privkey, proxy_certfile, proxy_sha1) = proxy_cert
    port = yield tls_intercepting_proxy(
        reactor, PROXY_FORWARD_CERT_PORT, _server_cert_options(proxy_privkey, proxy_certfile),
        "localhost", MATRIX_TLS_CERT_PORT,
        _client_cert_options(proxy_privkey, proxy_certfile, server_certfile),
    )
    comp, done = tls_cert_matrix_client(
        reactor, "localhost", PROXY_FORWARD_CERT_PORT, "tls_cert",
        tls=_ca_options(proxy_certfile),
    )
    try:
        session, details = yield _await_join(done)
        assert details.authmethod == "tls", details
        # the router authenticated the PROXY's identity, not the original client's
        assert details.authid == "proxy-forwarded", details
    finally:
        yield _safe_stop(comp)
        yield _stop_port(port)


@inlineCallbacks
def test_cryptosign_replay_refused(reactor, matrix_crossbar):
    """
    Replay resistance: capture the AUTHENTICATE signature from one successful WAMP-Cryptosign
    authentication, then replay it verbatim in a second session. The router refuses the replay,
    because it issues a fresh random challenge every time: the replayed signature was computed
    over the FIRST challenge, so the message it recovers no longer matches the new challenge
    ("message signed is bogus"). Run over plain TCP - replay resistance is a property of the
    fresh challenge, independent of TLS.
    """
    captured = {}
    # 1) record: a normal, successful cryptosign auth that captures the signature it sends
    comp1, done1 = recording_cryptosign_client(
        reactor, "localhost", MATRIX_PLAIN_PORT, "cs_opt", sink=captured, tls=None,
    )
    try:
        session, details = yield _await_join(done1)
        assert details.authrole == "authenticated", details
        assert details.authmethod == "cryptosign", details
    finally:
        yield _safe_stop(comp1)
    assert captured.get("signature"), "did not capture a signature from the first session"

    # 2) replay: a second session that returns the captured signature for the fresh challenge
    comp2, done2 = replay_cryptosign_client(
        reactor, "localhost", MATRIX_PLAIN_PORT, "cs_opt",
        signature=captured["signature"], tls=None,
    )
    try:
        yield _await_join(done2)
        assert False, "expected the router to refuse the replayed signature"
    except RuntimeError as e:
        assert "timed out" not in str(e), "replay was not refused; it timed out"
        assert "bogus" in str(e) or "not_authorized" in str(e), str(e)
    finally:
        yield _safe_stop(comp2)
