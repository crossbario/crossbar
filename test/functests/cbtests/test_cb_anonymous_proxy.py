###############################################################################
#
# Copyright (c) typedef int GmbH. Licensed under EUPLv1.2.
#
###############################################################################

import json
import subprocess
import sys
from functools import partial
from os import path

from autobahn.twisted.component import Component
from autobahn.twisted.wamp import ApplicationSession
from twisted.internet.defer import Deferred, inlineCallbacks, returnValue

# do not directly import fixtures, or session-scoped ones will get run
# twice.
from ..helpers import _cleanup_crossbar, _create_temp, start_crossbar

AUTH = {"anonymous-proxy": {"type": "static"}}
ALLOW_ALL = {"call": True, "register": True, "publish": True, "subscribe": True}


def _config(*transports):
    role = {"name": "frontend", "permissions": [{"uri": "", "match": "prefix", "allow": ALLOW_ALL}]}
    realms = [{"name": "realm1", "roles": [role]}]
    return {"version": 2, "workers": [{"type": "router", "realms": realms, "transports": list(transports)}]}


class _WaitFor(object):
    def __init__(self, done, text):
        self.data, self.done, self.text = "", done, text

    def write(self, data):
        print(data, end="")
        self.data += data
        if self.text in self.data and not self.done.called:
            self.done.callback(None)


@inlineCallbacks
def _join(reactor, cbdir, sock, url):
    """
    Join as a proxy which forwards the identity of a client. Returns the details of the session.
    """
    joined, closed = Deferred(), Deferred()

    class Client(ApplicationSession):
        def onConnect(self):
            extra = {"proxy_realm": "realm1", "proxy_authid": "joe", "proxy_authrole": "frontend"}
            self.join("realm1", ["anonymous-proxy"], authextra=extra)

        def onJoin(self, details):
            joined.callback(details)
            self.leave()

        def onLeave(self, details):
            if not joined.called:
                joined.errback(Exception("{}: {}".format(details.reason, details.message)))
            self.disconnect()

        def onDisconnect(self):
            closed.callback(None)

    endpoint = {"type": "unix", "path": path.join(cbdir, sock)}
    transport = {"url": url, "endpoint": endpoint, "max_retries": 0}
    if url.startswith("rs"):
        transport.update({"type": "rawsocket", "serializer": "cbor"})
    else:
        transport.update({"type": "websocket", "serializers": ["cbor"]})
    component = Component(transports=[transport], realm="realm1", session_factory=Client)
    component.start(reactor).addErrback(lambda _: None)
    joined.addTimeout(20, reactor)
    res = yield joined
    yield closed
    returnValue(res)


@inlineCallbacks
def test_unix_domain_sockets(request, reactor, virtualenv):
    """
    anonymous-proxy works on Unix domain sockets, with every type of transport (#2468).
    """

    def unix(ttype, sock, **config):
        return dict(config, type=ttype, id=sock.replace(".", "_"), endpoint={"type": "unix", "path": sock})

    ws = {"type": "websocket", "auth": AUTH}
    root = {"type": "static", "directory": "."}
    cbdir = _create_temp(request)
    config = _config(
        unix("rawsocket", "rs.sock", auth=AUTH),
        unix("websocket", "ws.sock", auth=AUTH),
        unix("web", "web.sock", paths={"/": root, "ws": ws}),
        unix(
            "universal",
            "uni.sock",
            rawsocket={"auth": AUTH},
            websocket={"ws1": ws},
            web={"paths": {"/": root, "ws2": ws}},
        ),
    )
    started = Deferred().addTimeout(60, reactor)
    out = _WaitFor(started, "NODE_BOOT_COMPLETE")
    protocol = yield start_crossbar(reactor, virtualenv, cbdir, config, stdout=out, stderr=out)
    request.addfinalizer(partial(_cleanup_crossbar, protocol))
    yield started

    for sock, url in [
        ("rs.sock", "rs://localhost"),
        ("ws.sock", "ws://localhost"),
        ("web.sock", "ws://localhost/ws"),
        ("uni.sock", "rs://localhost"),
        ("uni.sock", "ws://localhost/ws1"),
        ("uni.sock", "ws://localhost/ws2"),
    ]:
        details = yield _join(reactor, cbdir, sock, url)
        assert (details.authid, details.authrole) == ("joe", "frontend"), url


def test_tcp_refused(request):
    """
    A node which accepts anonymous-proxy on TCP does not start.
    """
    cbdir = _create_temp(request)
    endpoint = {"type": "tcp", "port": 7985}
    with open(path.join(cbdir, "config.json"), "w") as f:
        json.dump(_config({"type": "rawsocket", "endpoint": endpoint, "auth": AUTH}), f)
    exe = path.join(path.dirname(sys.executable), "crossbar")
    try:
        res = subprocess.run([exe, "start", "--cbdir", cbdir], capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as e:
        raise AssertionError("the node has started") from e
    print(res.stdout, res.stderr)
    assert res.returncode != 0
    assert "cryptosign2-proxy" in res.stdout + res.stderr
