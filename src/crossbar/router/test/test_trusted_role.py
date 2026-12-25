#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

from autobahn.twisted.wamp import ApplicationSession
from autobahn.wamp.exception import ApplicationError
from autobahn.wamp.types import ComponentConfig
from twisted.trial import unittest

from crossbar.router.role import RouterRoleStaticAuth
from crossbar.router.test.helpers import add_realm_to_router, make_router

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
