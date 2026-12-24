#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

from unittest import mock

from autobahn.exception import PayloadExceededError
from autobahn.wamp import message, role
from autobahn.wamp.exception import ApplicationError, SerializationError, TransportLost
from autobahn.wamp.request import Registration
from autobahn.wamp.types import CallDetails, CloseDetails, ComponentConfig
from twisted.internet.defer import succeed
from twisted.trial import unittest

from crossbar.router.role import RouterRoleStaticAuth
from crossbar.router.router import RouterFactory
from crossbar.worker.rlink import BridgeSession, RLinkLocalSession, RLinkRemoteSession
from crossbar.worker.types import RouterRealm

URI = "com.example.proc"


class TestForwardedCallErrors(unittest.TestCase):
    """
    A call forwarded over a link must never turn an error into a result (#2467).
    """

    def _forward(self, klass=RLinkRemoteSession):
        """
        Returns the session of the link that re-issues calls, the session of the link the calls
        arrive at, and the handler for the calls.
        """
        session = klass(ComponentConfig("realm1", {"rlink_manager": mock.Mock()}))
        other = mock.Mock()
        other.register.return_value = succeed(mock.Mock())
        replies = {"wamp.registration.list": {"exact": [1]}, "wamp.registration.get": {"id": 1, "uri": URI}}
        with (
            mock.patch.object(session, "call", lambda uri, *args: succeed(replies[uri])),
            mock.patch.object(session, "subscribe", return_value=succeed(None)),
        ):
            session._setup_invocation_forwarding(other)
            if not klass.IS_REMOTE_LEG:
                on_join = dict(call.args for call in other.on.call_args_list)["join"]
                on_join(None, None)
        session._transport, session._session_id = mock.Mock(), 1
        return session, other, other.register.call_args.args[0]

    def _call(self, on_call):
        details = CallDetails(
            Registration(None, 1, URI, None), caller=2, caller_authid="user2", caller_authrole="frontend"
        )
        return on_call("arg", details=details)

    def _assert_network_failure(self, res):
        error = self.failureResultOf(res, ApplicationError).value
        self.assertEqual(error.error, "wamp.error.network_failure")
        self.assertIn("may or may not have been executed", error.args[0])

    def test_link_closed_during_call(self):
        """
        Whatever the reason: it must not be passed on like an error of the procedure.
        """
        for klass in [RLinkRemoteSession, RLinkLocalSession]:
            for reason in ["wamp.close.normal", "wamp.close.transport_lost", "wamp.close.system_shutdown"]:
                session, _, on_call = self._forward(klass)
                res = self._call(on_call)
                self.assertNoResult(res)
                BridgeSession.onLeave(session, CloseDetails(reason, "bye"))
                self._assert_network_failure(res)

    def test_link_down(self):
        session, _, on_call = self._forward()
        session._transport = None
        self._assert_network_failure(self._call(on_call))
        session, _, on_call = self._forward()
        session._transport.send.side_effect = TransportLost()
        self._assert_network_failure(self._call(on_call))

    def test_procedure_error(self):
        """
        Passed on unchanged, also if it has the URI of a close reason.
        """
        for uri in ["com.example.denied", "wamp.close.normal", "wamp.error.canceled"]:
            session, _, on_call = self._forward()
            res = self._call(on_call)
            (request,) = session._call_reqs
            session.onMessage(message.Error(message.Call.MESSAGE_TYPE, request, uri, args=["no"], kwargs={"code": 23}))
            error = self.failureResultOf(res, ApplicationError).value
            self.assertEqual((error.error, error.args, error.kwargs), (uri, ("no",), {"code": 23}))

    def test_procedure_error_with_own_exception(self):
        """
        Autobahn maps some errors to exceptions that do not carry the error URI.
        """
        for uri, klass in [
            ("wamp.error.payload_size_exceeded", PayloadExceededError),
            ("wamp.error.invalid_payload", SerializationError),
        ]:
            session, _, on_call = self._forward()
            self.assertIs(session._uri_to_ecls[uri], klass)
            res = self._call(on_call)
            (request,) = session._call_reqs
            session.onMessage(message.Error(message.Call.MESSAGE_TYPE, request, uri, args=["no"]))
            error = self.failureResultOf(res, ApplicationError).value
            self.assertEqual((error.error, error.args), (uri, ("no",)))

    def test_canceled(self):
        _, _, on_call = self._forward()
        res = self._call(on_call)
        res.cancel()
        self.assertEqual(self.failureResultOf(res, ApplicationError).value.error, "wamp.error.canceled")

    def test_other_error(self):
        """
        Anything else is a bug on this node: the details are only for its log.
        """
        session, _, on_call = self._forward()
        session.log = mock.Mock()
        session._transport.send.side_effect = ValueError("secret detail")
        error = self.failureResultOf(self._call(on_call), ApplicationError).value
        self.assertEqual(error.error, "wamp.error.runtime_error")
        self.assertNotIn("secret detail", str(error))
        self.assertIn("secret detail", str(session.log.mock_calls))

    def test_caller_gone(self):
        """
        The link the call arrived from is lost: there is nobody left to receive the error.
        """
        session, other, on_call = self._forward()
        res = self._call(on_call)
        other._transport = None
        (request,) = session._call_reqs
        session.onMessage(message.Error(message.Call.MESSAGE_TYPE, request, "com.example.denied"))
        self.assertIsNone(self.successResultOf(res))


class _Session(object):
    def __init__(self, session_id, authrole, authmethod):
        self._session_id = session_id
        self._realm = "realm1"
        self._authid = "user{}".format(session_id)
        self._authrole = authrole
        self._authmethod = authmethod
        self._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=True)}
        self.received = []
        self._transport = mock.Mock()
        self._transport.send = self.received.append


class _LocalLeg(_Session, RLinkLocalSession):
    __init__ = _Session.__init__


class TestCalleeLost(unittest.TestCase):
    """
    The router sees a lost link as a callee that has disconnected (#2467).
    """

    def _error(self, callee):
        factory = RouterFactory("node1", "router1", None)
        factory.start_realm(RouterRealm(None, "realm-001", {"name": "realm1"}))
        router = factory.get("realm1")
        allow = {"call": True, "register": True, "publish": True, "subscribe": True}
        for name in ["frontend", "rlink"]:
            permissions = {"uri": "", "match": "prefix", "allow": allow}
            router.add_role(RouterRoleStaticAuth(router, name, default_permissions=permissions))
        caller = _Session(1, "frontend", "anonymous")
        for session in [caller, callee]:
            router._dealer.attach(session)
        router.process(callee, message.Register(1, URI))
        router.process(caller, message.Call(7, URI))
        self.assertEqual(caller.received, [])
        router._dealer.detach(callee)
        (reply,) = caller.received
        self.assertEqual((reply.request_type, reply.request), (message.Call.MESSAGE_TYPE, 7))
        return reply

    def test_link(self):
        for callee in [_Session(2, "rlink", "cryptosign2"), _LocalLeg(2, "trusted", None)]:
            reply = self._error(callee)
            self.assertEqual(reply.error, "wamp.error.network_failure")
            self.assertIn("may or may not have been executed", reply.args[0])

    def test_other_callee(self):
        """
        As required by the WAMP specification, "Callee Leaving During an RPC Invocation".
        """
        for callee in [_Session(2, "frontend", "anonymous"), _Session(2, "trusted", None)]:
            self.assertEqual(self._error(callee).error, "wamp.error.canceled")
