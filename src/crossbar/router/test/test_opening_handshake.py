#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

from unittest import mock

from autobahn.wamp import message
from autobahn.wamp.role import RoleSubscriberFeatures
from autobahn.wamp.types import TransportDetails
from twisted.internet import reactor
from twisted.internet.defer import Deferred, succeed
from twisted.internet.task import Clock
from twisted.trial import unittest

from crossbar.common.checkconfig import InvalidConfigException, check_rawsocket_options, check_websocket_options
from crossbar.router.protocol import (
    WampRawSocketServerFactory,
    WampRawSocketServerProtocol,
    WampWebSocketServerFactory,
)
from crossbar.router.session import RouterSession
from crossbar.router.test.helpers import RouterRealmContainer, add_realm_to_router, make_router
from crossbar.worker.proxy import ProxyFrontendSession

AUTH = {
    "ticket": {
        "type": "dynamic",
        "authenticator": "com.example.authenticate",
        "authenticator-realm": "realm1",
        "authenticator-role": "trusted",
    }
}
HELLO = message.Hello("realm1", {"subscriber": RoleSubscriberFeatures()}, ["ticket"], "user1")
AUTHENTICATE = message.Authenticate("secret")
VIOLATION = "wamp.error.protocol_violation"


class OpeningHandshake(object):
    """
    A client gets one attempt to authenticate per connection. The authenticator is only called
    once, and after ABORT the connection is closed and nothing is processed any more.
    """

    def setUp(self):
        self.clock = Clock()
        self.patch(reactor, "callLater", self.clock.callLater)
        self.calls = []

        router_factory, _, session_factory = make_router()
        self.worker = RouterRealmContainer(router_factory)
        router_factory._worker = self.worker
        self.router = add_realm_to_router(router_factory, session_factory, "realm1")

        def authenticate(*args):
            self.calls.append(Deferred())
            return self.calls[-1]

        self.successResultOf(self.router._realm.session.register(authenticate, "com.example.authenticate"))

        self.transport = mock.Mock(
            spec=WampRawSocketServerProtocol,
            _authid=None,
            _authmethod=None,
            _authprovider=None,
            _authrealm=None,
            _cbtid=None,
            transport_details=TransportDetails(),
            peer="",
        )
        self.transport.isOpen.return_value = True
        self.transport.factory = mock.Mock(_config={"auth": AUTH}, _cookiestore=None)
        self.session = self.make_session(router_factory)
        self.session.onOpen(self.transport)

    def _receive(self, *msgs):
        for msg in msgs:
            self.session.onMessage(msg)

    def _sent(self):
        return [call.args[0] for call in self.transport.send.call_args_list]

    def _assert_aborted(self, reason, before=(message.Challenge,)):
        sent = self._sent()
        self.assertEqual([type(msg) for msg in sent], [*before, message.Abort])
        self.assertEqual(sent[-1].reason, reason)
        self.transport.close.assert_called_once_with()

        # nothing is processed any more, including messages which would be valid
        calls = len(self.calls)
        self._receive(HELLO, AUTHENTICATE, message.Abort("wamp.close.normal"), message.Subscribe(1, "com.example.x"))
        self.assertEqual((len(self._sent()), len(self.calls)), (len(sent), calls))

    def test_authenticate_repeated(self):
        self._receive(HELLO, *[AUTHENTICATE] * 100)
        self.assertEqual(len(self.calls), 1)
        self._assert_aborted(VIOLATION)

    def test_late_result(self):
        """
        No WELCOME after ABORT, if the authenticator accepts the client later.
        """
        self._receive(HELLO, AUTHENTICATE, AUTHENTICATE)
        self._assert_aborted(VIOLATION)
        sent = len(self._sent())
        self.calls[0].callback("anonymous")
        self.assertEqual(len(self._sent()), sent)
        self.assertIsNone(self.session._session_id)

    def test_late_error(self):
        self._receive(HELLO, AUTHENTICATE, AUTHENTICATE)
        sent = len(self._sent())
        self.calls[0].errback(RuntimeError("denied"))
        self.assertEqual(len(self._sent()), sent)
        self.flushLoggedErrors()

    def test_authenticate_denied(self):
        self._receive(HELLO, AUTHENTICATE)
        self.calls[0].errback(RuntimeError("denied"))
        self._assert_aborted(self._sent()[-1].reason)
        self.assertEqual(len(self.calls), 1)
        self.flushLoggedErrors()

    def test_authenticate_first(self):
        self._receive(AUTHENTICATE)
        self._assert_aborted(VIOLATION, before=[])

    def test_hello_repeated(self):
        self._receive(HELLO, HELLO)
        self._assert_aborted(VIOLATION)

    def test_hello_while_authenticating(self):
        self._receive(HELLO, AUTHENTICATE, HELLO, AUTHENTICATE)
        self.assertEqual(len(self.calls), 1)
        self._assert_aborted(VIOLATION)

    def test_aborted_by_client(self):
        self._receive(HELLO, message.Abort("wamp.close.normal"))
        self.transport.close.assert_called_once_with()
        self._receive(HELLO, AUTHENTICATE)
        self.assertEqual(self.calls, [])

    def test_drop(self):
        """
        The connection is dropped if the client does not close it.
        """
        self._receive(AUTHENTICATE)
        self.clock.advance(4.9)
        self.transport.transport.abortConnection.assert_not_called()
        self.clock.advance(0.2)
        self.transport.transport.abortConnection.assert_called_once_with()

    def test_closed_in_time(self):
        self._receive(AUTHENTICATE)
        self.session.onClose(True)
        self.clock.advance(6)
        self.transport.transport.abortConnection.assert_not_called()


class TestRouterSession(OpeningHandshake, unittest.TestCase):
    def make_session(self, router_factory):
        return RouterSession(router_factory)

    def test_accepted(self):
        """
        One attempt per session: after GOODBYE, a client can join again on the same connection.
        """
        for n in range(2):
            self._receive(HELLO, AUTHENTICATE)
            self.calls[n].callback("anonymous")
            self.assertIsInstance(self._sent()[-1], message.Welcome)
            self._receive(message.Goodbye())
            self.assertIsInstance(self._sent()[-1], message.Goodbye)
        self.transport.close.assert_not_called()


class TestProxyFrontendSession(OpeningHandshake, unittest.TestCase):
    def make_session(self, router_factory):
        controller = mock.Mock()
        controller.personality.EXTRA_AUTH_METHODS = {}
        controller.has_realm.side_effect = self.worker.has_realm
        controller.has_role.side_effect = self.worker.has_role
        controller.get_service_session.side_effect = lambda *args: succeed(self.router._realm.session)
        self.backends = []

        def map_backend(*args):
            self.backends.append(Deferred())
            return self.backends[-1]

        controller.map_backend.side_effect = map_backend
        return ProxyFrontendSession(mock.Mock(worker=controller))

    def test_accepted(self):
        self._receive(HELLO, AUTHENTICATE)
        self.calls[0].callback("anonymous")
        self.assertEqual(len(self.backends), 1)
        self.transport.close.assert_not_called()

    def test_late_result(self):
        super().test_late_result()
        self.assertEqual(self.backends, [])


class TestLoginTimeout(unittest.TestCase):
    """
    A connection is dropped if the client has not joined in time.
    """

    def setUp(self):
        self.clock = Clock()
        self.patch(reactor, "callLater", self.clock.callLater)

    def _connect(self, factory_class, options, session=None):
        config = {"options": options} if options is not None else {}
        factory = mock.Mock(_config=config)
        proto = factory_class.protocol.__new__(factory_class.protocol)
        proto.factory, proto.transport, proto._session = factory, mock.Mock(), session
        base = factory_class.protocol.__mro__[2]
        with mock.patch.object(base, "connectionMade"):
            proto.connectionMade()
        return proto

    def _dropped_after(self, *args, **kwargs):
        proto = self._connect(*args, **kwargs)
        for seconds in range(1, 100):
            self.clock.advance(1)
            if proto.transport.abortConnection.called:
                return seconds
        return None

    def test_timeout(self):
        for factory in [WampWebSocketServerFactory, WampRawSocketServerFactory]:
            joining = mock.Mock(_session_id=None, _previous_session_id=None)
            for session in [None, joining]:
                self.assertEqual(self._dropped_after(factory, None, session), 30)
                self.assertEqual(self._dropped_after(factory, {"login_timeout": 5000}, session), 5)
                self.assertIsNone(self._dropped_after(factory, {"login_timeout": 0}, session))

    def test_joined(self):
        for session in [mock.Mock(_session_id=1), mock.Mock(_session_id=None, _previous_session_id=1)]:
            self.assertIsNone(self._dropped_after(WampRawSocketServerFactory, None, session))

    def test_connection_lost(self):
        proto = self._connect(WampRawSocketServerFactory, None)
        with mock.patch.object(type(proto).__mro__[2], "connectionLost"):
            proto.connectionLost(None)
        self.assertEqual(self.clock.getDelayedCalls(), [])

    def test_config(self):
        for check in [check_websocket_options, check_rawsocket_options]:
            check({"login_timeout": 10000})
            check({"login_timeout": 0})
            for value in [-1, 10, "10000"]:
                self.assertRaises(InvalidConfigException, check, {"login_timeout": value})
