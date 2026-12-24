###############################################################################
#
# Copyright (c) typedef int GmbH. Licensed under EUPLv1.2.
#
###############################################################################

from __future__ import print_function
from __future__ import absolute_import

import copy
import os
import re
from os.path import join

from functools import partial

from autobahn.exception import PayloadExceededError
from autobahn.wamp import types, exception
from autobahn.twisted.util import sleep
from autobahn.twisted.component import Component
from twisted.internet.defer import Deferred, FirstError, inlineCallbacks, DeferredList, returnValue
from twisted.logger import globalLogPublisher

import psutil
import treq
import pytest

# do not directly import fixtures, or session-scoped ones will get run
# twice.
from ..helpers import _cleanup_crossbar, start_crossbar, functest_session, _create_temp


class WaitForStarted(object):

    def __init__(self, done, success_string):
        self.data = ''
        self.done = done
        self.success_string = success_string

    def write(self, data):
        print(data, end='')
        if self.done.called:
            return

        # in case it's not line-buffered for some crazy reason
        self.data = self.data + data
        if self.success_string in self.data:
            self.done.callback(None)
        if "Address already in use" in self.data:
            self.done.errback(RuntimeError("Address already in use"))


@inlineCallbacks
def start_node(request, reactor, virtualenv, config, node_dir):
    listening = Deferred()

    success = 'NODE_BOOT_COMPLETE'
    for worker in config.get("workers"):
        for realm in worker.get("realms", []):
            if "rlinks" in realm:
                success = "Ok, router-to-router rlink000 started"

    protocol = yield start_crossbar(
            reactor, virtualenv,
            node_dir, config,
            stdout=WaitForStarted(listening, success),
            stderr=WaitForStarted(listening, success),
            log_level='debug' if request.config.getoption('logdebug', False) else False,
    )
    request.addfinalizer(partial(_cleanup_crossbar, protocol))
    yield listening
    returnValue(protocol)


@inlineCallbacks
def start_mesh(request, reactor, virtualenv):
    """
    Start node0 and node1, with an rlink from each node to the other.
    """
    tempdir = _create_temp(request)

    node0_dir = join(tempdir, "node0")
    os.mkdir(node0_dir)
    node1_dir = join(tempdir, "node1")
    os.mkdir(node1_dir)

    # burn in keys so they can match in the configs
    node_keys = [
        (join(node0_dir, "key.pub"), node0_pubkey),
        (join(node0_dir, "key.priv"), node0_privkey),
        (join(node1_dir, "key.pub"), node1_pubkey),
        (join(node1_dir, "key.priv"), node1_privkey),
    ]
    for fname, keydata in node_keys:
        with open(fname, "w") as f:
            f.write(keydata)

    # we start the two nodes in parallel because they each have to
    # connect to the other before they're "started" but we don't know
    # which one will "win" and connect first
    node0_d = start_node(request, reactor, virtualenv, node0_config, node0_dir)
    node1_d = start_node(request, reactor, virtualenv, node1_config, node1_dir)
    results = yield DeferredList([node0_d, node1_d])
    nodes = []
    for ok, res in results:
        if not ok:
            raise res
        nodes.append(res)
    protocol0, protocol1 = nodes

    print("Started rlink'd nodes:")

    print("  0: {}".format(protocol0))
    print("  1: {}".format(protocol1))

    print("-" * 80)

    # we could wait to see text of each node successfully connecting
    # to the other .. or we just wait a bit.
    yield sleep(5)
    returnValue([protocol0, protocol1])


@inlineCallbacks
def test_r2r(request, reactor, virtualenv):
    """
    Basic test of r2r links: two nodes, two clients.

    - node0 + node1 both have realm1
    - node0 + node1 both have "rlink" role for rlink
    - node0 makes rlink connection to node1
    - node1 makes rlink connection to node0 (full mesh)

    - alice connects to node0
    - alice registers "test.echo"
    - alice subscribes to "test.event"

    - bob connects to node1
    - bob calls "test.echo"
    - bob publishes to "test.event"
    """

    yield start_mesh(request, reactor, virtualenv)

    subscribed_d = Deferred()
    rpc_call_d = Deferred()
    print("start alice")
    # run alice first

    alice = Component(
        transports=[
            {"url": "ws://localhost:9080/ws", "type": "websocket"},  # node0
        ],
        realm="realm1",
    )

    @alice.on_join
    @inlineCallbacks
    def alice_join(session, details):
        print("\n\nalice joined\n")

        def a_thing(*args, **kw):
            print("received: a_thing: args={} kw={}".format(args, kw))
            reactor.callLater(3, session.leave)
        yield session.subscribe(a_thing, "test.a_thing")

        def rpc(*args, **kw):
            print("call: rpc: args={} kw={}".format(args, kw))
            reactor.callLater(1, rpc_call_d.callback, None)
            return "rpc return"
        yield session.register(rpc, "test.rpc")
        # XXX we don't know when the rlink registration goes all the way through...
        reactor.callLater(2.0, subscribed_d.callback, None)

    alice_done = alice.start(reactor)

    # wait until Alice actually subscribes before starting bob
    yield subscribed_d
    print("alice is subscribed + registered")

    print("start bob")

    bob = Component(
        transports=[{
            "url": "ws://localhost:9081/ws",  # node1
            "type": "websocket",
        }],
        realm="realm1",
    )

    @bob.on_join
    @inlineCallbacks
    def bob_join(session, details):
        print("bob joined: PID={x_cb_pid}".format(**details.authextra))
        print("publishing 'test.a_thing'")
        p = yield session.publish("test.a_thing", 3, 2, 1, options=types.PublishOptions(acknowledge=True))
        print("published {}".format(p))
        res = yield session.call("test.rpc", 1, 2, 3)
        print("test.rpc returned: {}".format(res))
        reactor.callLater(2, session.leave)

    bob_done = bob.start(reactor)
    print("bob is starting", bob_done, alice_done)
    yield rpc_call_d
    yield bob_done
    yield alice_done


@inlineCallbacks
def _join(reactor, port):
    """
    Join realm1 on the node listening on the given port, as an anonymous client. The
    authid is generated by the router, and hence differs from the authrole.
    """
    joined = Deferred()
    comp = Component(
        transports=[{"url": "ws://localhost:{}/ws".format(port), "type": "websocket"}], realm="realm1"
    )
    comp.on("join", lambda session, details: joined.callback((session, details)))
    comp.start(reactor)
    res = yield joined
    returnValue(res)


@inlineCallbacks
def _wait_until_forwarded(session, procedure, uri):
    """
    Wait until the rlink has forwarded a registration or subscription to the router of the session.
    """
    for _ in range(100):
        found = yield session.call(procedure, uri)
        if found:
            return
        yield sleep(.1)
    raise RuntimeError("{} was not forwarded over the rlink".format(uri))


def _with_disclose(config, disclose):
    """
    Returns the node configuration with disclosure switched on or off for all roles.
    """
    config = copy.deepcopy(config)
    for worker in config["workers"]:
        for realm in worker.get("realms", []):
            for role in realm["roles"]:
                for permission in role["permissions"]:
                    permission["disclose"] = {"caller": disclose, "publisher": disclose}
    return config


def _with_one_link(config, forward):
    """
    Returns the node configuration for a single link that forwards in both directions (the
    default), or without a link for the other node.
    """
    config = copy.deepcopy(config)
    for worker in config["workers"]:
        for realm in worker.get("realms", []):
            if not forward:
                del realm["rlinks"]
            for rlink in realm.get("rlinks", []):
                for key in [key for key in rlink if key.startswith("forward_")]:
                    del rlink[key]
    return config


@pytest.mark.parametrize("links", [1, 2])
@pytest.mark.parametrize("disclose", [True, False])
@inlineCallbacks
def test_r2r_disclosed_identity(request, reactor, virtualenv, monkeypatch, disclose, links):
    """
    The caller and publisher disclosed on the other node is the actual client (#2132). With
    disclosure off, calls and events arrive as well, but without identity (#2475).
    Tested in both directions.
    """
    for name in ["node0_config", "node1_config"]:
        config = _with_disclose(globals()[name], disclose)
        if links == 1:
            config = _with_one_link(config, forward=name == "node0_config")
        monkeypatch.setitem(globals(), name, config)
    yield start_mesh(request, reactor, virtualenv)

    alice, alice_details = yield _join(reactor, 9080)  # node0
    bob, bob_details = yield _join(reactor, 9081)  # node1

    try:
        for name, here, there, there_details in [
            ("alice", alice, bob, bob_details),
            ("bob", bob, alice, alice_details),
        ]:
            expected = (there_details.session, there_details.authid, there_details.authrole)
            if not disclose:
                expected = (None, None, None)
            assert there_details.authid != there_details.authrole
            procedure, topic = "test.whoami.{}".format(name), "test.topic.{}".format(name)
            published = Deferred()

            yield here.register(
                lambda details: [details.caller, details.caller_authid, details.caller_authrole],
                procedure,
                options=types.RegisterOptions(details_arg="details"),
            )
            yield here.subscribe(
                lambda details, published=published: published.callback(
                    (details.publisher, details.publisher_authid, details.publisher_authrole, details.forward_for)
                ),
                topic,
                options=types.SubscribeOptions(details_arg="details"),
            )
            yield _wait_until_forwarded(there, "wamp.registration.lookup", procedure)
            yield _wait_until_forwarded(there, "wamp.subscription.lookup", topic)

            yield there.publish(topic, options=types.PublishOptions(acknowledge=True))
            published.addTimeout(10, reactor)
            publisher = yield published
            assert publisher[:3] == expected
            if disclose:
                # the originating session first, then the session of the link on this node
                assert len(publisher[3]) == 2
                assert tuple(publisher[3][0][k] for k in ["session", "authid", "authrole"]) == expected
            else:
                assert publisher[3] is None

            caller = yield there.call(procedure)
            assert tuple(caller) == expected
    finally:
        for session in [alice, bob]:
            yield session.leave()


@inlineCallbacks
def test_client_forward_for_rejected(request, reactor, virtualenv):
    """
    A client can not claim to publish or call for another session (#2369): the message is
    rejected, and arrives neither on this node nor on the other one.
    """
    yield start_mesh(request, reactor, virtualenv)

    alice, _ = yield _join(reactor, 9080)  # node0
    bob, _ = yield _join(reactor, 9081)  # node1
    mallory, _ = yield _join(reactor, 9080)  # node0
    forged = [{"session": 666, "authid": "admin", "authrole": "admin"}]
    received = []

    try:
        for name, session in [("alice", alice), ("bob", bob)]:
            yield session.register(lambda: received.append("call"), "test.proc.{}".format(name))
            yield session.subscribe(lambda: received.append("event"), "test.topic.{}".format(name))
        yield _wait_until_forwarded(mallory, "wamp.registration.lookup", "test.proc.bob")
        yield _wait_until_forwarded(mallory, "wamp.subscription.lookup", "test.topic.bob")

        for name in ["alice", "bob"]:
            with pytest.raises(exception.ApplicationError) as error:
                yield mallory.call("test.proc.{}".format(name), options=types.CallOptions(forward_for=forged))
            assert error.value.error == "wamp.error.not_authorized"

            with pytest.raises(exception.ApplicationError) as error:
                yield mallory.publish(
                    "test.topic.{}".format(name),
                    options=types.PublishOptions(acknowledge=True, forward_for=forged),
                )
            assert error.value.error == "wamp.error.not_authorized"

        yield sleep(1)
        assert received == []
    finally:
        for session in [alice, bob, mallory]:
            yield session.leave()


def _kill_node(protocol):
    """
    Kill a node with all its workers, as in a crash.
    """
    controller = psutil.Process(protocol.transport.pid)
    for process in controller.children(recursive=True) + [controller]:
        process.kill()


@inlineCallbacks
def _call_error(session, procedure, *args):
    """
    Call the procedure, which must fail. Returns the error as received by the caller.
    """
    with pytest.raises(exception.ApplicationError) as error:
        res = yield session.call(procedure, *args)
        print("unexpected result of {}: {!r}".format(procedure, res))
    returnValue((error.value.error, list(error.value.args), error.value.kwargs))


@inlineCallbacks
def test_r2r_call_errors(request, reactor, virtualenv, monkeypatch):
    """
    An error of a call over a link arrives unchanged at the caller (#2467), in both directions.
    """
    config = _with_one_link(node1_config, forward=False)
    (role,) = [r for r in config["workers"][0]["realms"][0]["roles"] if r["name"] == "rlink"]
    forbidden = copy.deepcopy(role["permissions"][0])
    forbidden.update({"uri": "test.forbidden", "match": "exact"})
    forbidden["allow"]["call"] = False
    role["permissions"].append(forbidden)
    monkeypatch.setitem(globals(), "node0_config", _with_one_link(node0_config, forward=True))
    monkeypatch.setitem(globals(), "node1_config", config)
    yield start_mesh(request, reactor, virtualenv)

    alice, _ = yield _join(reactor, 9080)  # node0
    bob, _ = yield _join(reactor, 9081)  # node1

    def fail(kind):
        if kind == "application":
            raise exception.ApplicationError("com.example.denied", "no access", 23, reason="invalid amount")
        if kind == "payload":
            raise exception.ApplicationError("wamp.error.payload_size_exceeded", "too large")
        if kind == "other":
            raise ValueError("invalid value")

    try:
        for name, here, there in [("alice", alice, bob), ("bob", bob, alice)]:
            procedure = "test.fail.{}".format(name)
            yield here.register(fail, procedure)
            yield _wait_until_forwarded(there, "wamp.registration.lookup", procedure)

            for kind, expected in [
                ("application", ("com.example.denied", ["no access", 23], {"reason": "invalid amount"})),
                ("other", ("wamp.error.runtime_error", ["invalid value"], {})),
            ]:
                res = yield _call_error(there, procedure, kind)
                assert res == expected

            # Autobahn has an own exception class for this error
            with pytest.raises(PayloadExceededError, match="too large"):
                yield there.call(procedure, "payload")

            # a result which is None is still a result
            res = yield there.call(procedure, "none")
            assert res is None

        # an error of the other router: the link may not call this procedure on node1
        yield bob.register(lambda: "called", "test.forbidden")
        yield _wait_until_forwarded(alice, "wamp.registration.lookup", "test.forbidden")
        error, _, _ = yield _call_error(alice, "test.forbidden")
        assert error == "wamp.error.not_authorized"
    finally:
        for session in [alice, bob]:
            yield session.leave()


@pytest.mark.parametrize("caller_node", [0, 1])
@inlineCallbacks
def test_r2r_link_lost_during_call(request, reactor, virtualenv, monkeypatch, caller_node):
    """
    When the link is lost during a call, the caller gets an error saying so (#2467): the call
    was not canceled, and the procedure may have been executed. The one link is opened by node0,
    hence the caller is on the node which opened, or on the node which accepted the link.
    """
    monkeypatch.setitem(globals(), "node0_config", _with_one_link(node0_config, forward=True))
    monkeypatch.setitem(globals(), "node1_config", _with_one_link(node1_config, forward=False))
    nodes = yield start_mesh(request, reactor, virtualenv)

    caller, _ = yield _join(reactor, 9080 + caller_node)
    local, _ = yield _join(reactor, 9080 + caller_node)
    remote, _ = yield _join(reactor, 9081 - caller_node)
    leaver, _ = yield _join(reactor, 9081 - caller_node)
    called = {}

    def register(session, name):
        called[name] = Deferred()

        def procedure():
            called[name].callback(None)
            return Deferred()

        return session.register(procedure, "test.wait.{}".format(name))

    @inlineCallbacks
    def call(name):
        # returns when the call has arrived at the callee
        yield _wait_until_forwarded(caller, "wamp.registration.lookup", "test.wait.{}".format(name))
        res = _call_error(caller, "test.wait.{}".format(name))
        res.addTimeout(20, reactor)
        yield called[name]
        returnValue([res])

    for name, session in [("local", local), ("remote", remote), ("leaver", leaver)]:
        yield register(session, name)

    # a callee which leaves during a call: canceled, on this node as well as on the other one
    for name, session in [("local", local), ("leaver", leaver)]:
        (res,) = yield call(name)
        yield session.leave()
        error, _, _ = yield res
        assert error == "wamp.error.canceled"

    # the link is lost
    (res,) = yield call("remote")
    _kill_node(nodes[1 - caller_node])
    error, args, _ = yield res
    assert error == "wamp.error.network_failure"
    assert "may or may not have been executed" in args[0]
    yield caller.leave()


node0_pubkey = """
creator: integration-test
created-at: 2020-05-14T00:00:00.000Z
machine-id: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
public-key-ed25519: 97474dca6e3d1bccf2ab0dea030bde7799c4cbdb6e6f73304b33bfbf0d6a147f
public-adr-eth: 0x1d6BbB05ab6cDb8CaA68C7F462321e49D27225F6
"""

node0_privkey = """
creator: integration-test
created-at: 2020-05-14T00:00:00.00Z
machine-id: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
public-key-ed25519: 97474dca6e3d1bccf2ab0dea030bde7799c4cbdb6e6f73304b33bfbf0d6a147f
public-adr-eth: 0x1d6BbB05ab6cDb8CaA68C7F462321e49D27225F6
private-key-ed25519: a13a0850e231e9e350aac1ad22a691becbfd3afd74b913a33f6a840322d75677
private-key-eth: a640ff23c9392dc1c43c440d70f1a6bff9562eef948def31ca4a28ac2de05c79
"""

node1_pubkey = """
creator: integration-test
created-at: 2020-05-14T00:00:00.00Z
machine-id: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
public-key-ed25519: 2ecd87909589f02938bd0d9e3a57489339c17509b13d8044974a7f47ba99f355
public-adr-eth: 0x656215F3966FBe27E1CA2Cb04308fDB0db7002Fa
"""

node1_privkey = """
creator: integration-test
created-at: 2020-05-14T00:00:00.00Z
machine-id: aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
public-key-ed25519: 2ecd87909589f02938bd0d9e3a57489339c17509b13d8044974a7f47ba99f355
public-adr-eth: 0x656215F3966FBe27E1CA2Cb04308fDB0db7002Fa
private-key-ed25519: 54f3758b91a2bd55a026f36a0a3f76b6507797c71595c088ac5d1418ddaded48
private-key-eth: 9467229e53579a46a781c447b1a0a8de22d177b20a1c4dbfe9e9e22bc8761337
"""

node0_config = {
    "$schema": "https://raw.githubusercontent.com/crossbario/crossbar/master/crossbar.json",
    "version": 2,
    "controller": {
    },
    "workers": [
        {
            "type": "router",
            "realms": [
                {
                    "name": "realm1",
                    "rlinks": [
                        {
#                            "id": "node0_to_node1",
                            "realm": "realm1",
                            "forward_local_invocations": True,
                            "forward_remote_invocations": False,
                            "forward_local_events": True,
                            "forward_remote_events": False,
                            "transport": {
                                "type": "rawsocket",
                                "serializer": "cbor",
                                "endpoint": {
                                    "type": "tcp",
                                    "host": "localhost",
                                    "port": 8091
                                },
                                "url": "rs://localhost:8091"
                            }
                        }
                    ],
                    "roles": [
                        {
                            "name": "anonymous",
                            "permissions": [
                                {
                                    "uri": "",
                                    "match": "prefix",
                                    "allow": {
                                        "call": True,
                                        "register": True,
                                        "publish": True,
                                        "subscribe": True
                                    },
                                    "disclose": {
                                        "caller": True,
                                        "publisher": True
                                    },
                                    "cache": True
                                }
                            ]
                        },
                        {
                            "name": "rlink",
                            "permissions": [
                                {
                                    "uri": "",
                                    "match": "prefix",
                                    "allow": {
                                        "call": True,
                                        "register": True,
                                        "publish": True,
                                        "subscribe": True
                                    },
                                    "disclose": {
                                        "caller": True,
                                        "publisher": True
                                    },
                                    "cache": True
                                }
                            ]
                        }
                    ]
                }
            ],
            "transports": [
                {
                    "type": "rawsocket",
                    "endpoint": {
                        "type": "tcp",
                        "port": 8090,
                        "backlog": 1024
                    },
                    "options": {
                        "max_message_size": 1048576
                    },
                    "serializers": ["cbor", "msgpack", "json"],
                    "auth": {
                        "cryptosign2": {
                            "type": "static",
                            "principals": {
                                "rlink": {
                                    "realm": "realm1",
                                    "role": "rlink",
                                    "authorized_keys": [
                                        "97474dca6e3d1bccf2ab0dea030bde7799c4cbdb6e6f73304b33bfbf0d6a147f",
                                        "2ecd87909589f02938bd0d9e3a57489339c17509b13d8044974a7f47ba99f355",
                                        "298209e5752fa70b722ed40d97b623d2ba07558b4400fd20a2b876ce52b41987"
                                    ]
                                }
                            }
                        }
                    }
                },
                {
                    "type": "web",
                    "endpoint": {
                        "type": "tcp",
                        "port": 9080,
                        "backlog": 1024
                    },
                    "paths": {
                        "/": {
                            "type": "static",
                            "directory": "../web",
                            "options": {
                                "enable_directory_listing": True
                            }
                        },
                        "ws": {
                            "type": "websocket",
                            "serializers": [
                                "cbor", "msgpack", "json"
                            ],
                            "options": {
                                "allowed_origins": ["*"],
                                "allow_null_origin": True,
                                "enable_webstatus": False,
                                "max_frame_size": 1048576,
                                "max_message_size": 1048576,
                                "auto_fragment_size": 65536,
                                "fail_by_drop": True,
                                "open_handshake_timeout": 2500,
                                "close_handshake_timeout": 1000,
                                "auto_ping_interval": 10000,
                                "auto_ping_timeout": 5000,
                                "auto_ping_size": 12,
                                "auto_ping_restart_on_any_traffic": True,
                                "compression": {
                                    "deflate": {
                                        "request_no_context_takeover": False,
                                        "request_max_window_bits": 13,
                                        "no_context_takeover": False,
                                        "max_window_bits": 13,
                                        "memory_level": 5
                                    }
                                }
                            }
                        },
                        "info": {
                            "type": "nodeinfo"
                        }
                    }
                }
            ]
        }
    ]
}

node1_config = {
    "$schema": "https://raw.githubusercontent.com/crossbario/crossbar/master/crossbar.json",
    "version": 2,
    "controller": {
    },
    "workers": [
        {
            "type": "router",
            "realms": [
                {
                    "name": "realm1",
                    "rlinks": [
                        {
#                            "id": "node1_to_node0",
                            "realm": "realm1",
                            "forward_local_invocations": True,
                            "forward_remote_invocations": False,
                            "forward_local_events": True,
                            "forward_remote_events": False,
                            "transport": {
                                "type": "rawsocket",
                                "serializer": "cbor",
                                "endpoint": {
                                    "type": "tcp",
                                    "host": "localhost",
                                    "port": 8090
                                },
                                "url": "rs://localhost:8090"
                            }
                        }
                    ],
                    "roles": [
                        {
                            "name": "anonymous",
                            "permissions": [
                                {
                                    "uri": "",
                                    "match": "prefix",
                                    "allow": {
                                        "call": True,
                                        "register": True,
                                        "publish": True,
                                        "subscribe": True
                                    },
                                    "disclose": {
                                        "caller": True,
                                        "publisher": True
                                    },
                                    "cache": True
                                }
                            ]
                        },
                        {
                            "name": "rlink",
                            "permissions": [
                                {
                                    "uri": "",
                                    "match": "prefix",
                                    "allow": {
                                        "call": True,
                                        "register": True,
                                        "publish": True,
                                        "subscribe": True
                                    },
                                    "disclose": {
                                        "caller": True,
                                        "publisher": True
                                    },
                                    "cache": True
                                }
                            ]
                        }
                    ]
                }
            ],
            "transports": [
                {
                    "type": "rawsocket",
                    "endpoint": {
                        "type": "tcp",
                        "port": 8091,
                        "backlog": 1024
                    },
                    "options": {
                        "max_message_size": 1048576
                    },
                    "serializers": ["cbor", "msgpack", "json"],
                    "auth": {
                        "cryptosign2": {
                            "type": "static",
                            "principals": {
                                "rlink": {
                                    "realm": "realm1",
                                    "role": "rlink",
                                    "authorized_keys": [
                                        "97474dca6e3d1bccf2ab0dea030bde7799c4cbdb6e6f73304b33bfbf0d6a147f",
                                        "2ecd87909589f02938bd0d9e3a57489339c17509b13d8044974a7f47ba99f355",
                                        "298209e5752fa70b722ed40d97b623d2ba07558b4400fd20a2b876ce52b41987"
                                    ]
                                }
                            }
                        }
                    }
                },
                {
                    "type": "web",
                    "endpoint": {
                        "type": "tcp",
                        "port": 9081,
                        "backlog": 1024
                    },
                    "paths": {
                        "/": {
                            "type": "static",
                            "directory": "../web",
                            "options": {
                                "enable_directory_listing": True
                            }
                        },
                        "ws": {
                            "type": "websocket",
                            "serializers": [
                                "cbor", "msgpack", "json"
                            ],
                            "options": {
                                "allowed_origins": ["*"],
                                "allow_null_origin": True,
                                "enable_webstatus": False,
                                "max_frame_size": 1048576,
                                "max_message_size": 1048576,
                                "auto_fragment_size": 65536,
                                "fail_by_drop": True,
                                "open_handshake_timeout": 2500,
                                "close_handshake_timeout": 1000,
                                "auto_ping_interval": 10000,
                                "auto_ping_timeout": 5000,
                                "auto_ping_size": 12,
                                "auto_ping_restart_on_any_traffic": True,
                                "compression": {
                                    "deflate": {
                                        "request_no_context_takeover": False,
                                        "request_max_window_bits": 13,
                                        "no_context_takeover": False,
                                        "max_window_bits": 13,
                                        "memory_level": 5
                                    }
                                }
                            }
                        },
                        "info": {
                            "type": "nodeinfo"
                        }
                    }
                }
            ]
        }
    ]
}

