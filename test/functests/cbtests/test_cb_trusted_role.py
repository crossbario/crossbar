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

ALLOW_ALL = {"call": True, "register": True, "publish": True, "subscribe": True}


def _config(**component):
    def transport(name, endpoint, auth):
        return {"type": "rawsocket", "id": name, "serializers": ["cbor"], "endpoint": endpoint, "auth": auth}

    dynamic = {"type": "dynamic", "authenticator": "test.authenticate", "authenticator-realm": "realm1"}
    worker = {
        "type": "router",
        "realms": [
            {
                "name": "realm1",
                "roles": [{"name": "frontend", "permissions": [{"uri": "", "match": "prefix", "allow": ALLOW_ALL}]}],
            }
        ],
        "transports": [
            transport("static", {"type": "tcp", "port": 7981}, {"anonymous": {"type": "static", "role": "frontend"}}),
            transport("dynamic", {"type": "tcp", "port": 7982}, {"anonymous": dynamic}),
            transport("proxy", {"type": "unix", "path": "proxy.sock"}, {"anonymous-proxy": {"type": "static"}}),
        ],
    }
    if component:
        worker["components"] = [dict(component, type="class", classname="a.B", realm="realm1")]
    return {"version": 2, "workers": [worker]}


class _WaitFor(object):
    def __init__(self, done, text):
        self.data, self.done, self.text = "", done, text

    def write(self, data):
        print(data, end="")
        self.data += data
        if self.text in self.data and not self.done.called:
            self.done.callback(None)


@inlineCallbacks
def _join(reactor, endpoint, authmethod="anonymous", authextra=None):
    """
    Join the realm. Returns the session and its details, or None and the reason for denying it.
    """
    outcome = Deferred()

    class Client(ApplicationSession):
        def onConnect(self):
            self.join("realm1", [authmethod], authextra=authextra)

        def onJoin(self, details):
            outcome.callback((self, details))

        def onLeave(self, details):
            if not outcome.called:
                outcome.callback((None, details))
            self.disconnect()

    transport = {"type": "rawsocket", "url": "rs://localhost", "endpoint": endpoint, "serializer": "cbor", "max_retries": 0}
    component = Component(transports=[transport], realm="realm1", session_factory=Client)
    component.start(reactor).addErrback(lambda _: None)
    outcome.addTimeout(20, reactor)
    res = yield outcome
    returnValue(res)


@inlineCallbacks
def test_trusted_not_for_clients(request, reactor, virtualenv):
    """
    Neither a dynamic authenticator nor a proxy can make a client a trusted session (#2370).
    """
    cbdir = _create_temp(request)
    started = Deferred()
    out = _WaitFor(started, "NODE_BOOT_COMPLETE")
    protocol = yield start_crossbar(reactor, virtualenv, cbdir, _config(), stdout=out, stderr=out)
    request.addfinalizer(partial(_cleanup_crossbar, protocol))
    yield started

    def tcp(port):
        return {"type": "tcp", "host": "localhost", "port": port}

    backend, details = yield _join(reactor, tcp(7981))
    assert details.authrole == "frontend"
    roles = []
    yield backend.register(lambda *args: {"role": roles.pop()}, "test.authenticate")

    def proxy(role):
        endpoint = {"type": "unix", "path": path.join(cbdir, "proxy.sock")}
        extra = {"proxy_realm": "realm1", "proxy_authid": "joe", "proxy_authrole": role}
        return _join(reactor, endpoint, "anonymous-proxy", extra)

    def dynamic(role):
        roles.append(role)
        return _join(reactor, tcp(7982))

    for join in [dynamic, proxy]:
        session, details = yield join("frontend")
        assert details.authrole == "frontend"
        yield session.leave()

        session, details = yield join("trusted")
        assert session is None
        assert details.reason == "wamp.error.not_authorized"
        assert "trusted" in details.message

    yield backend.leave()


def test_trusted_component_refused(request):
    """
    A node with a trusted component in its configuration does not start.
    """
    exe = path.join(path.dirname(sys.executable), "crossbar")

    def run(command, role):
        cbdir = _create_temp(request)
        with open(path.join(cbdir, "config.json"), "w") as f:
            json.dump(_config(role=role), f)
        res = subprocess.run([exe, command, "--cbdir", cbdir], capture_output=True, text=True, timeout=60)
        print(res.stdout, res.stderr)
        return res

    assert run("check", "frontend").returncode == 0
    assert run("check", "trusted").returncode != 0
    res = run("start", "trusted")
    assert res.returncode != 0
    assert 'the role "trusted" is reserved' in res.stdout + res.stderr
