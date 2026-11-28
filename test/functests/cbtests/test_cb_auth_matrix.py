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

This file starts with the WAMP-Cryptosign-over-TLS cells, reached **directly**:

- channel binding not requested  -> succeeds
- channel binding requested      -> succeeds (and binds with tls-exporter on TLS 1.3)
- router requires binding, client requests it     -> succeeds
- router requires binding, client does not        -> denied (fail closed)

TLS client-certificate auth, the no-TLS cells and the TLS-intercepting-proxy column are
added by later commits of the same matrix.
"""

from __future__ import print_function
from __future__ import absolute_import

from autobahn.twisted.util import sleep
from twisted.internet.defer import (
    Deferred, DeferredList, FirstError, inlineCallbacks, returnValue,
)
from twisted.internet.ssl import CertificateOptions
from OpenSSL import crypto

from ..helpers import cryptosign_matrix_client


MATRIX_TLS_PORT = 6600


def _ca_options(certfile):
    """
    A ``CertificateOptions`` that trusts ``certfile`` as the only CA (no hostname
    verification, matching the self-signed certs the fixtures use).
    """
    with open(certfile, 'r') as f:
        cert = crypto.load_certificate(crypto.FILETYPE_PEM, f.read())
    return CertificateOptions(caCerts=[cert])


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
