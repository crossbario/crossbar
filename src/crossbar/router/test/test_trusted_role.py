#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import os
from unittest import mock

from autobahn.twisted.wamp import ApplicationSession
from autobahn.wamp import message
from autobahn.wamp.exception import ApplicationError
from autobahn.wamp.role import RoleSubscriberFeatures
from autobahn.wamp.types import ComponentConfig, Deny, TransportDetails
from twisted.internet.address import UNIXAddress
from twisted.test.iosim import FakeTransport
from twisted.trial import unittest

from crossbar.router.auth import cryptosign
from crossbar.router.protocol import WampRawSocketServerFactory, WampRawSocketServerProtocol
from crossbar.router.role import RouterRoleStaticAuth
from crossbar.router.session import RouterSession
from crossbar.router.test.helpers import (
    RouterRealmContainer,
    add_realm_to_router,
    connect_application_session,
    make_router,
)
from crossbar.webservice import rest, wap
from crossbar.worker.router import RouterController

ALLOW_ALL = {"call": True, "register": True, "publish": True, "subscribe": True}


class TestTrustedRole(unittest.TestCase):
    """
    What the internal sessions of the router can do with the authrole "trusted" (#2370).
    """

    def setUp(self):
        self.router_factory, _, self.session_factory = make_router()
        self.router = add_realm_to_router(self.router_factory, self.session_factory, "realm1")
        self.agent = self.router._realm.session

    def _add(self, authrole, authid="user1"):
        session = ApplicationSession(ComponentConfig("realm1"))
        self.session_factory.add(session, self.router, authid=authid, authrole=authrole)
        self.assertTrue(session.is_attached())
        return session

    def _add_role(self, name, uri="", allow=ALLOW_ALL):
        permissions = [{"uri": uri, "match": "prefix", "allow": allow}]
        self.router.add_role(RouterRoleStaticAuth(self.router, name, permissions=permissions))

    def test_service_agent(self):
        """
        The service agent of a realm is trusted, and provides the meta API.
        """
        self.assertEqual(self.agent.authrole, "trusted")
        client = self._add("anonymous")
        self.assertEqual(self.successResultOf(client.call("wamp.session.list")), [client._session_id])

    def test_reserved_namespace(self):
        """
        Only trusted sessions can register and publish below "wamp.".
        """
        self.successResultOf(self._add("trusted").register(lambda: None, "wamp.example.proc"))
        res = self._add("anonymous").register(lambda: None, "wamp.example.proc2")
        self.assertEqual(self.failureResultOf(res, ApplicationError).value.error, "wamp.error.invalid_uri")

    def test_role_reserved(self):
        with self.assertRaises(Exception):
            self._add_role("trusted")
        self.assertNotIsInstance(self.router._roles["trusted"], RouterRoleStaticAuth)

    def test_protected_from_kill(self):
        """
        The meta API does not show trusted sessions, and does not kill them.
        """
        client, trusted = self._add("anonymous", "client"), self._add("trusted", "internal")
        self.assertEqual(self.successResultOf(client.call("wamp.session.list")), [client._session_id])
        for session in [trusted, self.agent]:
            res = client.call("wamp.session.kill", session._session_id)
            self.assertEqual(self.failureResultOf(res, ApplicationError).value.error, "wamp.error.no_such_session")
        self.assertEqual(self.successResultOf(client.call("wamp.session.kill_by_authid", "internal")), [])
        self.assertEqual(self.successResultOf(client.call("wamp.session.kill_by_authrole", "trusted")), [])
        self.assertTrue(trusted.is_attached())
        self.assertTrue(self.agent.is_attached())

    def test_ordinary_role(self):
        """
        Any other session has the permissions of its role, also when embedded.
        """
        self._add_role("frontend", "com.example.", {"register": True})
        session = self._add("frontend")
        self.successResultOf(session.register(lambda: None, "com.example.proc"))
        res = session.register(lambda: None, "com.other.proc")
        self.assertEqual(self.failureResultOf(res, ApplicationError).value.error, "wamp.error.not_authorized")


class TestTrustedRoleRefused(unittest.TestCase):
    """
    No session of a client, or of user code embedded in a worker, gets the authrole "trusted",
    however it joins (#2370).
    """

    def setUp(self):
        self.router_factory, _, self.session_factory = make_router()
        self.router_factory._worker = RouterRealmContainer(self.router_factory)
        self.router = add_realm_to_router(self.router_factory, self.session_factory, "realm1")

    def _join(self, auth, authmethod, authextra=None, authrole=None, ticket=None):
        """
        Join over a connection to the router. Returns the authrole of the session, or the
        reason and message if it was denied.
        """
        outcome = []

        class Client(ApplicationSession):
            def onConnect(self):
                self.join("realm1", [authmethod], "user1", authrole, authextra)

            def onChallenge(self, challenge):
                return ticket

            def onJoin(self, details):
                outcome.append(details.authrole)

            def onLeave(self, details):
                outcome.append((details.reason, details.message))

        factory = WampRawSocketServerFactory(self.session_factory, {"auth": auth, "options": {"login_timeout": 0}})
        _, pump = connect_application_session(factory, Client, ComponentConfig("realm1"))
        pump.flush()
        return outcome[0]

    def _assert_denied(self, *args, **kwargs):
        outcome = self._join(*args, **kwargs)
        self.assertNotEqual(outcome, "trusted")
        reason, message = outcome
        self.assertEqual(reason, "wamp.error.not_authorized")
        self.assertIn("trusted", message)

    def test_static(self):
        self.assertEqual(self._join({"anonymous": {"type": "static"}}, "anonymous"), "anonymous")
        self._assert_denied({"anonymous": {"type": "static", "role": "trusted"}}, "anonymous")
        principals = {"user1": {"ticket": "secret", "role": "trusted"}}
        self._assert_denied({"ticket": {"type": "static", "principals": principals}}, "ticket", ticket="secret")

    def test_dynamic(self):
        """
        Whatever a dynamic authenticator returns: it is user code.
        """
        results = []
        self.successResultOf(
            self.router._realm.session.register(lambda *args: results.pop(), "com.example.authenticate")
        )
        auth = {
            "anonymous": {
                "type": "dynamic",
                "authenticator": "com.example.authenticate",
                "authenticator-realm": "realm1",
                # the authenticator itself is called by the service agent of the router
                "authenticator-role": "trusted",
            }
        }
        results.append("anonymous")
        self.assertEqual(self._join(auth, "anonymous"), "anonymous")
        for result in ["trusted", {"role": "trusted"}, {"role": "trusted", "authid": "user2", "realm": "realm1"}]:
            results.append(result)
            self._assert_denied(auth, "anonymous")
        auth["anonymous"]["default-role"] = "trusted"
        results.append({"authid": "user2"})
        self._assert_denied(auth, "anonymous")

    def test_requested_by_client(self):
        """
        The authrole a client asks for is not used.
        """
        for auth in [{}, {"anonymous": {"type": "static"}}]:
            self.assertEqual(self._join(auth, "anonymous", authrole="trusted"), "anonymous")

    def test_anonymous_proxy(self):
        def authextra(role):
            return {"proxy_realm": "realm1", "proxy_authid": "user1", "proxy_authrole": role}

        # anonymous-proxy is only allowed on Unix domain sockets (#2468)
        self.patch(FakeTransport, "getHost", lambda _: UNIXAddress("router.sock"))
        auth = {"anonymous-proxy": {"type": "static"}}
        self.assertEqual(self._join(auth, "anonymous-proxy", authextra("anonymous")), "anonymous")
        self._assert_denied(auth, "anonymous-proxy", authextra("trusted"))

    def test_cryptosign_proxy(self):
        """
        Also not when the proxy is authorized, and has proven possession of its key.
        """
        for klass in [cryptosign.PendingAuthCryptosignProxy, cryptosign.PendingAuthCryptosign2Proxy]:
            pending = klass(1, TransportDetails(), self.router_factory._worker, {"type": "static", "principals": {}})
            for role in ["anonymous", "trusted"]:
                pending._forwarded_principal = {"realm": "realm1", "authid": "user1", "role": role}
                res = pending._on_verified()
                if role == "trusted":
                    self.assertIsInstance(res, Deny)
                    self.assertEqual(res.reason, "wamp.error.not_authorized")
                else:
                    self.assertEqual(res.authrole, role)

    def test_cookie(self):
        """
        A cookie store may still have sessions authenticated by an older version.
        """
        for role in ["anonymous", "trusted"]:
            transport = mock.Mock(
                spec=WampRawSocketServerProtocol,
                _authid="user1",
                _authrole=role,
                _authmethod="ticket",
                _authprovider="cookie",
                _authrealm="realm1",
                _authextra={},
                _cbtid=None,
                _serializer=mock.Mock(),
                transport_details=TransportDetails(),
            )
            session = RouterSession(self.router_factory)
            transport.factory = mock.Mock()
            transport.factory._config = {"auth": {"cookie": {}}}
            session.onOpen(transport)
            transport._serializer.stats.return_value = {}
            self.addCleanup(session.onClose, True)
            session.onMessage(message.Hello("realm1", {"subscriber": RoleSubscriberFeatures()}, ["cookie"]))
            (reply,) = [call.args[0] for call in transport.send.call_args_list]
            if role == "trusted":
                self.assertIsInstance(reply, message.Abort)
                self.assertEqual(reply.reason, "wamp.error.not_authorized")
                self.assertIn("trusted", reply.message)
            else:
                self.assertIsInstance(reply, message.Welcome)
                self.assertEqual(reply.authrole, role)

    def _worker(self):
        worker = mock.Mock(spec=RouterController)
        worker._router_session_factory = self.session_factory
        worker.has_role.return_value = True
        worker.config.extra.cbdir = os.getcwd()
        return worker

    def _assert_not_added(self, res, count):
        error = self.failureResultOf(res, ApplicationError).value
        self.assertEqual(error.error, "crossbar.error.invalid_configuration")
        self.assertIn("trusted", error.args[0])
        self.assertEqual(len(self.session_factory._app_sessions), count)

    def test_http_bridge(self):
        """
        The session used for the requests of HTTP clients.
        """
        count = len(self.session_factory._app_sessions)
        resource = mock.Mock()
        self._assert_not_added(
            rest._create_resource(resource, self._worker(), {"realm": "realm1", "role": "trusted"}), count
        )
        self.successResultOf(rest._create_resource(resource, self._worker(), {"realm": "realm1"}))

    def test_wap(self):
        count = len(self.session_factory._app_sessions)
        templates = self.mktemp()
        os.mkdir(templates)
        config = {
            "templates": os.path.abspath(templates),
            "wamp": {"realm": "realm1", "authrole": "trusted"},
            "routes": [],
        }
        self._assert_not_added(wap.WapResource(self._worker(), config, "/").start(), count)

    def test_embedded_component(self):
        """
        Also when started with the management API, which does not check the node configuration.
        """
        controller = RouterController.__new__(RouterController)
        controller.components, controller.components_shared = {}, {}
        controller._router_session_factory = self.session_factory
        controller._router_factory = self.router_factory
        controller.personality = mock.Mock()
        controller._realm = "crossbar"
        component = {
            "type": "class",
            "classname": "crossbar.worker.test.examples.goodclass.AppSession",
            "realm": "realm1",
            "role": "trusted",
        }
        count = len(self.session_factory._app_sessions)
        config = mock.patch.object(RouterController, "config", mock.Mock())
        with config, self.assertRaises(ApplicationError) as error:
            controller.start_router_component("component1", component)
        self.assertEqual(error.exception.error, "crossbar.error.invalid_configuration")
        self.assertIn("trusted", error.exception.args[0])
        self.assertEqual((controller.components, len(self.session_factory._app_sessions)), ({}, count))
