#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import os
from unittest import mock

from autobahn.twisted.component import Component
from autobahn.twisted.wamp import ApplicationSession
from autobahn.wamp import message
from autobahn.wamp.exception import ApplicationError
from autobahn.wamp.role import RoleSubscriberFeatures
from autobahn.wamp.types import TransportDetails
from twisted.internet import reactor
from twisted.internet.address import IPv4Address, UNIXAddress
from twisted.internet.defer import Deferred, inlineCallbacks
from twisted.trial import unittest

from crossbar.personality import Personality
from crossbar.router.protocol import WampRawSocketServerFactory, WampWebSocketServerFactory
from crossbar.router.test.helpers import RouterRealmContainer, add_realm_to_router, make_router
from crossbar.worker.proxy import ProxyFrontendSession
from crossbar.worker.router import RouterController

AUTH = {"anonymous-proxy": {"type": "static"}}


class TestAnonymousProxyTransport(unittest.TestCase):
    """
    With the authmethod "anonymous-proxy", the identity which the peer forwards is applied
    without authentication: only accept it on a Unix domain socket (#2468).

    These tests use real sockets, and do not check the configuration of the transport.
    """

    def setUp(self):
        self.router_factory, _, self.session_factory = make_router()
        self.router_factory._worker = RouterRealmContainer(self.router_factory)
        add_realm_to_router(self.router_factory, self.session_factory, "realm1")

    @inlineCallbacks
    def _join(self, ttype, unix):
        """
        Returns the authid and authrole of the session, or the reason and message if it was denied.
        """
        if ttype == "rawsocket":
            factory, url = WampRawSocketServerFactory(self.session_factory, {"auth": AUTH}), "rs://localhost"
        else:
            config = {"type": "websocket", "auth": AUTH}
            factory = WampWebSocketServerFactory(self.session_factory, self.mktemp(), config, None)
            url = "ws://localhost"

        if unix:
            path = self.mktemp()
            path = os.path.relpath(path) if len(path) > 100 else path
            port = reactor.listenUNIX(path, factory)
            endpoint = {"type": "unix", "path": path}
        else:
            port = reactor.listenTCP(0, factory, interface="127.0.0.1")
            endpoint = {"type": "tcp", "host": "127.0.0.1", "port": port.getHost().port}
        self.addCleanup(port.stopListening)

        joined, closed = Deferred(), Deferred()

        class Client(ApplicationSession):
            def onConnect(self):
                extra = {"proxy_realm": "realm1", "proxy_authid": "joe", "proxy_authrole": "anonymous"}
                self.join("realm1", ["anonymous-proxy"], authextra=extra)

            def onJoin(self, details):
                joined.callback((details.authid, details.authrole))
                self.leave()

            def onLeave(self, details):
                if not joined.called:
                    joined.callback((details.reason, details.message))
                self.disconnect()

            def onDisconnect(self):
                closed.callback(None)

        transport = {"type": ttype, "url": url, "endpoint": endpoint, "max_retries": 0}
        transport.update({"serializer": "cbor"} if ttype == "rawsocket" else {"serializers": ["cbor"]})
        component = Component(transports=[transport], realm="realm1", session_factory=Client)
        component.start(reactor).addErrback(lambda _: None)
        joined.addTimeout(10, reactor)
        res = yield joined
        yield closed
        return res

    @inlineCallbacks
    def test_unix(self):
        for ttype in ["rawsocket", "websocket"]:
            res = yield self._join(ttype, unix=True)
            self.assertEqual(res, ("joe", "anonymous"))

    @inlineCallbacks
    def test_tcp_denied(self):
        for ttype in ["rawsocket", "websocket"]:
            reason, message = yield self._join(ttype, unix=False)
            self.assertEqual(reason, "wamp.error.not_authorized")
            self.assertIn("Unix domain socket", message)

    def test_proxy_worker(self):
        """
        A proxy worker accepts connections with its own session class.
        """
        for host in [UNIXAddress("router.sock"), IPv4Address("TCP", "127.0.0.1", 8080)]:
            controller = mock.Mock(personality=Personality)
            controller.has_realm.return_value = controller.has_role.return_value = True
            session = ProxyFrontendSession(mock.Mock(worker=controller))
            session.transport = transport = mock.Mock(
                _authid=None, _authrealm=None, _cbtid=None, transport_details=TransportDetails()
            )
            self.addCleanup(session.onClose, True)
            transport.transport.getHost.return_value = host
            session._transport_config = {"auth": AUTH}
            extra = {"proxy_realm": "realm1", "proxy_authid": "joe", "proxy_authrole": "anonymous"}
            hello = message.Hello(
                "realm1", {"subscriber": RoleSubscriberFeatures()}, authmethods=["anonymous-proxy"], authextra=extra
            )
            with mock.patch.object(session, "frontend_accepted", return_value=mock.Mock()) as accepted:
                self.successResultOf(session._process_Hello(hello))
            if isinstance(host, UNIXAddress):
                (accept,) = accepted.call_args.args
                self.assertEqual((accept.authid, accept.authrole), ("joe", "anonymous"))
            else:
                self.assertFalse(accepted.called)
                (reply,) = [call.args[0] for call in transport.send.call_args_list]
                self.assertIsInstance(reply, message.Abort)
                self.assertEqual(reply.reason, "wamp.error.not_authorized")
                self.assertIn("Unix domain socket", reply.message)


class TestStartWebService(unittest.TestCase):
    """
    The management API can add a WebSocket path to a transport which is already running (#2468).
    """

    def test_start_web_transport_service(self):
        for endpoint in [{"type": "unix", "path": "web.sock"}, {"type": "tcp", "port": 8080}]:
            transport = mock.Mock(
                spec=Personality.RouterWebTransport,
                config={"type": "web", "endpoint": endpoint, "paths": {}},
                state=Personality.RouterTransport.STATE_STARTED,
                root={},
            )
            controller = RouterController.__new__(RouterController)
            controller.personality = Personality
            controller.transports, controller._uri_prefix = {"transport1": transport}, "crossbar.worker.worker1"
            services = mock.patch.dict(Personality.WEB_SERVICE_FACTORIES, {"websocket": mock.Mock()})
            with mock.patch.object(controller, "publish"), services:
                config = {"type": "websocket", "auth": AUTH}
                res = controller.start_web_transport_service("transport1", "ws", config)
            if endpoint["type"] == "unix":
                self.successResultOf(res)
                self.assertIn("ws", transport.root)
            else:
                error = self.failureResultOf(res, ApplicationError).value
                self.assertEqual(error.error, "crossbar.error.invalid_configuration")
                self.assertIn("anonymous-proxy", str(error))
                self.assertEqual(transport.root, {})
