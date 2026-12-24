###############################################################################
#
# Copyright (c) typedef int GmbH. Licensed under EUPLv1.2.
#
###############################################################################

# client -> proxy worker -> router worker, with the proxy->backend connection running over
# TCP (and TLS) and authenticated using "cryptosign2-proxy", or legacy "cryptosign-proxy" (#2465).

from functools import partial
from os.path import join
from subprocess import check_call

import pytest
from autobahn.twisted.component import Component
from autobahn.twisted.util import sleep
from autobahn.wamp.auth import create_authenticator
from twisted.internet.defer import Deferred, DeferredList, inlineCallbacks, returnValue

from ..helpers import _cleanup_crossbar, _create_temp, start_crossbar
from .test_rlink_proxy_mesh import WaitForStarted, node0_privkey, node0_pubkey, node1_privkey

REALM = "realm1"

# router worker listening transports
BACKEND_LISTED = 7201
BACKEND_UNLISTED = 7202
BACKEND_TLS = 7203
BACKEND_APP = 7204
BACKEND_LEGACY = 7205

# proxy worker listening transports, named by the backend they connect to
PROXY_LISTED = 7211
PROXY_UNLISTED = 7212
PROXY_TLS = 7213
PROXY_TLS_UNBOUND = 7214
PROXY_LEGACY = 7215


def _tag(keyfile, name):
    for line in keyfile.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip()


NODE_PUBKEY = _tag(node0_pubkey, "public-key-ed25519")
OTHER_PUBKEY = _tag(node1_privkey, "public-key-ed25519")
OTHER_PRIVKEY = _tag(node1_privkey, "private-key-ed25519")


def _role(name):
    return {
        "name": name,
        "permissions": [{
            "uri": "", "match": "prefix",
            "allow": {"call": True, "register": True, "publish": True, "subscribe": True},
        }],
    }


def _backend_transport(id, port, pubkey, tls=None, method="cryptosign2-proxy", principal=None, **auth):
    endpoint = {"type": "tcp", "port": port}
    if tls:
        endpoint["tls"] = tls
    return {
        "id": id, "type": "rawsocket", "endpoint": endpoint, "serializers": ["cbor"],
        "auth": {
            method: dict(
                type="static",
                principals={"node1": dict(principal or {}, authorized_keys=[pubkey])},
                **auth
            )
        },
    }


def _proxy_worker(id, port, backend_port, tls=None, method="cryptosign2-proxy", **auth):
    endpoint = {"type": "tcp", "host": "localhost", "port": backend_port}
    if tls:
        endpoint["tls"] = tls
    return {
        "type": "proxy", "id": id,
        "routes": {REALM: {"app": "backend", "authenticator": "backend"}},
        "connections": {
            "backend": {
                "transport": {
                    "type": "rawsocket", "endpoint": endpoint, "url": "rs://localhost", "serializer": "cbor",
                },
                "auth": {method: dict(type="static", **auth)},
            }
        },
        "transports": [{
            "id": "ws_{}".format(id), "type": "websocket", "endpoint": {"type": "tcp", "port": port},
            "url": "ws://localhost:{}".format(port), "serializers": ["cbor"],
            "auth": {
                "anonymous": {"type": "static", "role": "app"},
                "ticket": {
                    "type": "dynamic", "authenticator": "test.authenticate",
                    "authenticator-realm": REALM, "authenticator-role": "authenticator",
                },
            },
        }],
    }


@pytest.fixture(scope="module")
def proxy_node(request, reactor, virtualenv):
    tempdir = _create_temp(request)
    with open(join(tempdir, "key.pub"), "w") as f:
        f.write(node0_pubkey)
    with open(join(tempdir, "key.priv"), "w") as f:
        f.write(node0_privkey)
    key, cert = join(tempdir, "tls.key"), join(tempdir, "tls.crt")
    check_call([
        "openssl", "req", "-nodes", "-new", "-x509", "-newkey", "rsa:2048", "-keyout", key, "-out", cert,
        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
    ])
    client_tls = {"hostname": "localhost", "trust_root": cert}

    config = {
        "version": 2,
        "controller": {"id": "node1"},
        "workers": [
            {
                "type": "router", "id": "router1",
                "realms": [{"name": REALM, "roles": [_role("app"), _role("authenticator")]}],
                "transports": [
                    _backend_transport("listed", BACKEND_LISTED, NODE_PUBKEY),
                    _backend_transport("unlisted", BACKEND_UNLISTED, OTHER_PUBKEY),
                    _backend_transport("tls", BACKEND_TLS, NODE_PUBKEY, tls={"key": key, "certificate": cert},
                                       channel_binding="required"),
                    _backend_transport("legacy", BACKEND_LEGACY, NODE_PUBKEY, method="cryptosign-proxy",
                                       principal={"realm": REALM, "role": "app"}),
                    {
                        "id": "app", "type": "rawsocket", "endpoint": {"type": "tcp", "port": BACKEND_APP},
                        "serializers": ["cbor"],
                        "auth": {"anonymous": {"type": "static", "role": "authenticator"}},
                    },
                ],
            },
            _proxy_worker("listed", PROXY_LISTED, BACKEND_LISTED),
            _proxy_worker("unlisted", PROXY_UNLISTED, BACKEND_UNLISTED),
            _proxy_worker("tls", PROXY_TLS, BACKEND_TLS, tls=client_tls, channel_binding="required"),
            _proxy_worker("tls_unbound", PROXY_TLS_UNBOUND, BACKEND_TLS, tls=client_tls),
            _proxy_worker("legacy", PROXY_LEGACY, BACKEND_LEGACY, method="cryptosign-proxy"),
        ],
    }

    listening = Deferred()
    protocol = pytest.blockon(start_crossbar(
        reactor, virtualenv, tempdir, config,
        stdout=WaitForStarted(listening, "NODE_BOOT_COMPLETE"),
        stderr=WaitForStarted(listening, "NODE_BOOT_COMPLETE"),
        log_level="debug" if request.config.getoption("logdebug", False) else False,
    ))
    request.addfinalizer(partial(_cleanup_crossbar, protocol))
    timeout = sleep(60)
    pytest.blockon(DeferredList([timeout, listening], fireOnOneErrback=True, fireOnOneCallback=True))
    assert listening.called, "timeout waiting for crossbar to start"
    return protocol


def _connect(reactor, port, authentication=None, authenticator=None, rawsocket=False):
    """
    Connect once. The Deferred fires with ("joined", session, details) or ("left", reason).
    """
    transport = {"type": "websocket", "url": "ws://localhost:{}".format(port), "serializers": ["cbor"]}
    if rawsocket:
        transport = {
            "type": "rawsocket", "url": "rs://localhost:{}".format(port), "serializer": "cbor",
            "endpoint": {"type": "tcp", "host": "localhost", "port": port},
        }
    comp = Component(transports=[dict(transport, max_retries=0)], realm=REALM, authentication=authentication or {})
    done = Deferred()

    def fire(res):
        if not done.called:
            done.callback(res)

    @comp.on_connect
    def connected(session, _):
        if authenticator:
            session.add_authenticator(authenticator)

    comp.on("join", lambda session, details: fire(("joined", session, details)))
    comp.on("leave", lambda session, details: fire(("left", details)))
    comp.on("disconnect", lambda session, was_clean=False: fire(("left", None)))
    comp.start(reactor).addErrback(lambda _: None)
    reactor.callLater(30, fire, ("timeout",))
    return done


@inlineCallbacks
def _join(reactor, port, **kw):
    res = yield _connect(reactor, port, **kw)
    assert res[0] == "joined", res
    returnValue((res[1], res[2]))


@inlineCallbacks
def _assert_not_joined(reactor, port, **kw):
    res = yield _connect(reactor, port, **kw)
    assert res[0] == "left", res
    returnValue(res[1])


@pytest.mark.parametrize(
    "port", [PROXY_LISTED, PROXY_TLS, PROXY_LEGACY], ids=["tcp", "tls-channel-binding", "legacy"]
)
@inlineCallbacks
def test_listed_proxy(reactor, proxy_node, port):
    session, details = yield _join(reactor, port)
    try:
        assert details.realm == REALM
        assert details.authrole == "app"
        # messages do reach the router worker, and come back
        yield session.register(lambda x: x + 1, "test.add1.{}".format(port))
        res = yield session.call("test.add1.{}".format(port), 2)
        assert res == 3
    finally:
        session.leave()


@inlineCallbacks
def test_unlisted_proxy_denied(reactor, proxy_node):
    yield _assert_not_joined(reactor, PROXY_UNLISTED)


@inlineCallbacks
def test_missing_channel_binding_denied(reactor, proxy_node):
    yield _assert_not_joined(reactor, PROXY_TLS_UNBOUND)


@pytest.mark.parametrize("port", [PROXY_LISTED, PROXY_LEGACY], ids=["cryptosign2", "legacy"])
@inlineCallbacks
def test_proxy_service_session(reactor, proxy_node, port):
    # a dynamic authenticator on the proxy is called via a service session to the backend
    auth_session, _ = yield _join(reactor, BACKEND_APP, rawsocket=True)
    calls = []

    def authenticate(realm, authid, details):
        calls.append(authid)
        assert details["ticket"] == "secret"
        return {"realm": realm, "authid": authid, "role": "app"}

    registration = yield auth_session.register(authenticate, "test.authenticate")
    try:
        session, details = yield _join(
            reactor, port, authentication={"ticket": {"authid": "alice", "ticket": "secret"}}
        )
        assert calls == ["alice"]
        assert (details.authid, details.authrole) == ("alice", "app")
        session.leave()
    finally:
        # wait until the router has removed it: the next test registers the same procedure
        yield registration.unregister()
        auth_session.leave()


@pytest.mark.parametrize(
    "claimed_pubkey, reason",
    [
        (None, "requires 'pubkey'"),
        (OTHER_PUBKEY, "does not match any authorized_keys"),
        (NODE_PUBKEY, "signature verification failed"),
    ],
    ids=["no-key", "unlisted", "unproven"],
)
@inlineCallbacks
def test_forged_identity_denied(reactor, proxy_node, claimed_pubkey, reason):
    # connect to the backend directly, claiming an already authenticated identity
    authenticator = create_authenticator(
        "cryptosign2-proxy",
        privkey=OTHER_PRIVKEY,
        authextra={
            "proxy_realm": REALM, "proxy_authid": "forged", "proxy_authrole": "authenticator", "proxy_authextra": None,
        },
    )
    if claimed_pubkey:
        authenticator.authextra["pubkey"] = claimed_pubkey
    else:
        del authenticator.authextra["pubkey"]
    # do answer a challenge, but without having the private key for the claimed public key
    authenticator.on_challenge = lambda session, challenge: "ab" * 64
    details = yield _assert_not_joined(reactor, BACKEND_LISTED, rawsocket=True, authenticator=authenticator)
    assert reason in details.message, details


@pytest.mark.parametrize(
    "claimed_pubkey, reason",
    [
        (None, "requires 'pubkey'"),
        (OTHER_PUBKEY, "does not match any one of authorized_keys"),
        (NODE_PUBKEY, "invalid signature"),
    ],
    ids=["no-key", "unlisted", "unproven"],
)
@inlineCallbacks
def test_forged_identity_denied_legacy(reactor, proxy_node, claimed_pubkey, reason):
    authenticator = create_authenticator(
        "cryptosign-proxy",
        privkey=OTHER_PRIVKEY,
        authid="node1",
        authextra={
            "proxy_realm": REALM, "proxy_authid": "forged", "proxy_authrole": "authenticator", "proxy_authextra": None,
        },
    )
    if claimed_pubkey:
        authenticator.authextra["pubkey"] = claimed_pubkey
    else:
        del authenticator.authextra["pubkey"]
    authenticator.on_challenge = lambda session, challenge: "ab" * 96
    details = yield _assert_not_joined(reactor, BACKEND_LEGACY, rawsocket=True, authenticator=authenticator)
    assert reason in details.message, details
