#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

from unittest import mock

from autobahn.twisted.wamp import ApplicationSession
from autobahn.wamp import message, role
from autobahn.wamp.types import Accept, CloseDetails, Deny, HelloDetails, TransportDetails
from twisted.trial import unittest

from crossbar.router.auth import anonymous, cryptosign
from crossbar.router.role import RouterRoleStaticAuth
from crossbar.router.router import RouterFactory
from crossbar.router.session import RouterSession
from crossbar.worker.rlink import RLinkLocalSession
from crossbar.worker.types import RouterRealm

FORWARD_FOR = [{"session": 666, "authid": "admin", "authrole": "admin"}]


class _Session(object):
    """
    A session attached to the router, recording the messages it receives.
    """

    def __init__(self, session_id, authrole, authmethod):
        self._session_id = session_id
        self._realm = "realm1"
        self._authid = "user{}".format(session_id)
        self._authrole = authrole
        self._authmethod = authmethod
        self._session_roles = {
            "callee": role.RoleCalleeFeatures(call_canceling=True),
            "subscriber": role.RoleSubscriberFeatures(),
        }
        self.received = []
        self._transport = mock.Mock()
        self._transport.send = self.received.append


class TestForwardFor(unittest.TestCase):
    """
    Only router-to-router links may send ``forward_for`` (#2369).
    """

    def setUp(self):
        factory = RouterFactory("node1", "router1", None)
        factory.start_realm(RouterRealm(None, "realm-001", {"name": "realm1"}))
        self.router = factory.get("realm1")
        allow = {"call": True, "register": True, "publish": True, "subscribe": True}
        permissions = {"uri": "", "match": "prefix", "allow": allow, "disclose": {"caller": True, "publisher": True}}
        for name in ["frontend", "rlink"]:
            self.router.add_role(RouterRoleStaticAuth(self.router, name, default_permissions=permissions))

        self.client = self._attach(_Session(1, "frontend", "anonymous"))
        self.other = self._attach(_Session(2, "frontend", "anonymous"))

    def _attach(self, session):
        self.router._broker.attach(session)
        self.router._dealer.attach(session)
        return session

    def _prepare(self):
        self.router.process(self.other, message.Subscribe(1, "com.example.topic"))
        self.router.process(self.other, message.Register(2, "com.example.proc"))
        del self.other.received[:]

    def _publish(self, session, forward_for=FORWARD_FOR):
        self._prepare()
        self.router.process(
            session, message.Publish(7, "com.example.topic", args=[], acknowledge=True, forward_for=forward_for)
        )
        return [msg for msg in self.other.received if isinstance(msg, message.Event)]

    def _assert_accepted(self, session):
        (event,) = self._publish(session)
        self.assertEqual((event.publisher, event.publisher_authid), (666, "admin"))
        self.assertEqual([ff["session"] for ff in event.forward_for], [666, session._session_id])

    def _assert_rejected(self, session):
        self.assertEqual(self._publish(session), [])
        (reply,) = session.received
        self.assertIsInstance(reply, message.Error)
        self.assertEqual((reply.request, reply.error), (7, "wamp.error.not_authorized"))

    def test_client_rejected(self):
        self._assert_rejected(self.client)

    def test_client_empty_accepted(self):
        for forward_for in [None, []]:
            (event,) = self._publish(self.client, forward_for)
            self.assertEqual((event.publisher, event.forward_for), (1, None))

    def test_trusted_rejected(self):
        self._assert_rejected(self._attach(_Session(3, "trusted", None)))

    def test_rlink_accepted(self):
        for session_id, authmethod in [(3, "cryptosign2"), (4, "cryptosign")]:
            self._assert_accepted(self._attach(_Session(session_id, "rlink", authmethod)))

    def test_rlink_role_from_other_authmethod_rejected(self):
        # e.g. an embedded component (no authmethod), or an identity asserted by a proxy
        for session_id, authmethod in [(3, None), (4, "anonymous"), (5, "ticket"), (6, "cryptosign2-proxy")]:
            self._assert_rejected(self._attach(_Session(session_id, "rlink", authmethod)))

    def test_local_rlink_leg_accepted(self):
        class Local(_Session, RLinkLocalSession):
            __init__ = _Session.__init__

        self._assert_accepted(self._attach(Local(3, "trusted", None)))

    def test_client_requests_rejected(self):
        for msg in [
            message.Call(7, "com.example.proc", forward_for=FORWARD_FOR),
            message.Register(7, "com.example.proc2", forward_for=FORWARD_FOR),
            message.Unregister(7, 1, forward_for=FORWARD_FOR),
            message.Subscribe(7, "com.example.topic2", forward_for=FORWARD_FOR),
            message.Unsubscribe(7, 1, forward_for=FORWARD_FOR),
        ]:
            self._prepare()
            del self.client.received[:]
            self.router.process(self.client, msg)
            (reply,) = self.client.received
            self.assertIsInstance(reply, message.Error)
            self.assertEqual((reply.request_type, reply.request), (msg.MESSAGE_TYPE, 7))
            self.assertEqual(reply.error, "wamp.error.not_authorized")
            self.assertEqual(self.other.received, [])

    def test_unacknowledged_publish_dropped(self):
        self._prepare()
        self.router.process(self.client, message.Publish(7, "com.example.topic", forward_for=FORWARD_FOR))
        self.assertEqual((self.client.received, self.other.received), ([], []))

    def test_testament_dropped(self):
        """
        The router publishes a testament for the session that left it.
        """
        self._prepare()
        session = RouterSession(self.router._factory)
        session._router = self.router
        session._session_id, session._realm = 3, "realm1"
        session._authid, session._authrole, session._authmethod = "user3", "frontend", "anonymous"
        self.router.attach(session)
        for scope in ["detached", "destroyed"]:
            testament = message.Publish(7, "com.example.topic", args=[scope], forward_for=FORWARD_FOR)
            session._testaments[scope].append(testament)
        session._testaments["destroyed"].append(message.Publish(8, "com.example.topic", args=["honest"]))
        with mock.patch.object(self.router, "_session_left"):
            session.onLeave(CloseDetails())
        self.assertEqual([msg.args for msg in self.other.received], [["honest"]])

    def test_cancel_dropped(self):
        self._prepare()
        self.router.process(self.client, message.Call(6, "com.example.proc"))
        (invocation,) = self.other.received
        self.router.process(self.client, message.Cancel(6, forward_for=FORWARD_FOR))
        self.assertEqual((self.client.received, self.other.received), ([], [invocation]))

    def test_callee_rejected(self):
        """
        A callee can not forge the identity disclosed to the caller. The caller gets an error.
        """
        for make in [
            lambda request: message.Yield(request, args=["result"], forward_for=FORWARD_FOR),
            lambda request: message.Error(
                message.Invocation.MESSAGE_TYPE, request, "com.example.error", forward_for=FORWARD_FOR
            ),
        ]:
            self._prepare()
            del self.client.received[:]
            self.router.process(self.client, message.Call(6, "com.example.proc"))
            (invocation,) = self.other.received
            self.router.process(self.other, make(invocation.request))
            (reply,) = self.client.received
            self.assertIsInstance(reply, message.Error)
            self.assertEqual((reply.request, reply.error), (6, "wamp.error.not_authorized"))
            self.assertIsNone(reply.forward_for)


class _LocalLeg(_Session, RLinkLocalSession):
    """
    The local leg of a link handles the received message object itself, without serialization.
    """

    __init__ = _Session.__init__

    def attach(self):
        self._transport.send = lambda msg: (self.onMessage(msg), self.received.append(msg))
        return self


class TestDisclosure(unittest.TestCase):
    """
    Links always receive the originating session, and must always send it. A client only
    receives it if ``disclose`` is on for the role of the sending session (#2475).
    """

    def setUp(self):
        factory = RouterFactory("node1", "router1", None)
        factory.start_realm(RouterRealm(None, "realm-001", {"name": "realm1"}))
        self.router = factory.get("realm1")
        self._sessions = 0

    def _role(self, name, disclose):
        allow = {"call": True, "register": True, "publish": True, "subscribe": True}
        permissions = {
            "uri": "",
            "match": "prefix",
            "allow": allow,
            "disclose": {"caller": disclose, "publisher": disclose},
        }
        self.router.add_role(RouterRoleStaticAuth(self.router, name, default_permissions=permissions))

    def _attach(self, authrole="frontend", authmethod="anonymous", klass=_Session):
        self._sessions += 1
        session = klass(self._sessions, authrole, authmethod)
        if klass is _LocalLeg:
            session.attach()
        self.router._broker.attach(session)
        self.router._dealer.attach(session)
        return session

    def _event(self, receivers, sender, forward_for=None):
        """
        Publish an event, and return the identity information received by each receiver.
        """
        for receiver in receivers:
            self.router.process(receiver, message.Subscribe(1, "com.example.topic"))
            del receiver.received[:]
        self.router.process(sender, message.Publish(7, "com.example.topic", args=[], forward_for=forward_for))
        res = []
        for receiver in receivers:
            (event,) = receiver.received
            identity = (event.publisher, event.publisher_authid, event.publisher_authrole)
            res.append((identity, event.forward_for and [ff["session"] for ff in event.forward_for]))
        return res

    def _invocation(self, receiver, sender, forward_for=None):
        self.router.process(receiver, message.Register(1, "com.example.proc"))
        del receiver.received[:]
        self.router.process(sender, message.Call(7, "com.example.proc", args=[], forward_for=forward_for))
        (invocation,) = receiver.received
        identity = (invocation.caller, invocation.caller_authid, invocation.caller_authrole)
        return identity, invocation.forward_for and [ff["session"] for ff in invocation.forward_for]

    def test_first_hop(self):
        """
        Sent by a client on this router: ``forward_for`` is not set.
        """
        for disclose in [True, False]:
            self._role("frontend", disclose)
            self._role("rlink", False)
            sender = self._attach()
            origin = ((sender._session_id, sender._authid, "frontend"), None)
            expected = origin if disclose else ((None, None, None), None)

            link, client = self._attach("rlink", "cryptosign2"), self._attach()
            self.assertEqual(self._event([link, client], sender), [origin, expected])
            for receiver in [link, client]:
                res = self._invocation(receiver, sender)
                self.assertEqual(res, origin if receiver is link else expected)
                self.router._dealer.detach(receiver)
            for session in [link, client]:
                self.router._broker.detach(session)

    def test_forwarded(self):
        """
        Received over a link: the setting for the role of the link applies on this router.
        """
        for disclose in [True, False]:
            self._role("frontend", not disclose)
            self._role("rlink", disclose)
            sender = self._attach("rlink", "cryptosign2")
            origin = ((666, "admin", "admin"), [666, sender._session_id])
            expected = origin if disclose else ((None, None, None), None)

            link, client = self._attach("rlink", "cryptosign2"), self._attach()
            self.assertEqual(self._event([link, client], sender, FORWARD_FOR), [origin, expected])
            for receiver in [link, client]:
                res = self._invocation(receiver, sender, FORWARD_FOR)
                self.assertEqual(res, origin if receiver is link else expected)
                self.router._dealer.detach(receiver)
            for session in [link, client]:
                self.router._broker.detach(session)

    def test_forwarded_over_local_leg(self):
        """
        The setting for the role of links also applies to the local leg, which is "trusted".
        Without such a role on this node, the originating session is disclosed.
        """
        self._role("frontend", False)
        link, client = self._attach("trusted", None, _LocalLeg), self._attach()
        origin = ((666, "admin", "admin"), [666, link._session_id])
        hidden = ((None, None, None), None)
        with mock.patch.object(ApplicationSession, "onMessage"):
            for disclose, expected in [(None, origin), (True, origin), (False, hidden)]:
                if disclose is not None:
                    self._role("rlink", disclose)
                self.assertEqual(self._event([client], link, FORWARD_FOR), [expected])
                self.assertEqual(self._invocation(client, link, FORWARD_FOR), expected)
                self.router._dealer.detach(client)
                self.router._dealer.attach(client)

    def test_local_leg_does_not_leak(self):
        """
        The local leg of a link and other embedded sessions receive message objects: what is
        only meant for the link must not show up in the message for the others.
        """
        self._role("frontend", False)
        local, client = self._attach("trusted", None, _LocalLeg), self._attach()
        sender = self._attach()
        origin = ((sender._session_id, sender._authid, "frontend"), None)
        with mock.patch.object(ApplicationSession, "onMessage"):
            self.assertEqual(self._event([local, client], sender), [origin, ((None, None, None), None)])

    def test_first_hop_traced(self):
        """
        When tracing, the last receiver gets its own message.
        """
        self._role("frontend", False)
        self._role("rlink", False)
        sender, link, client = self._attach(), self._attach("rlink", "cryptosign2"), self._attach()
        origin = ((sender._session_id, sender._authid, "frontend"), None)
        hidden = ((None, None, None), None)
        self.router._factory._worker = mock.Mock()
        self.router._is_traced = True
        for receiver, expected in [(link, origin), (client, hidden)]:
            self.assertEqual(self._event([receiver], sender), [expected])
            self.router._broker.detach(receiver)

    def test_interrupt(self):
        for disclose in [True, False]:
            self._role("frontend", False)
            self._role("rlink", disclose)
            link, callee = self._attach("rlink", "cryptosign2"), self._attach()
            self._invocation(callee, link, FORWARD_FOR)
            self.router.process(link, message.Cancel(7, forward_for=FORWARD_FOR))
            interrupt = callee.received[-1]
            self.assertIsInstance(interrupt, message.Interrupt)
            self.assertEqual(interrupt.forward_for is not None, disclose)
            self.router._dealer.detach(callee)

    def test_link_must_send_forward_for(self):
        """
        Otherwise, the link itself would be taken for the originating session.
        """
        self._role("frontend", True)
        self._role("rlink", True)
        client = self._attach()
        self.router.process(client, message.Subscribe(1, "com.example.topic"))
        self.router.process(client, message.Register(2, "com.example.proc"))
        del client.received[:]
        for link in [self._attach("rlink", "cryptosign2"), self._attach("trusted", None, _LocalLeg)]:
            for msg in [
                message.Publish(7, "com.example.topic", acknowledge=True),
                message.Publish(7, "com.example.topic", acknowledge=True, forward_for=[]),
                message.Call(7, "com.example.proc"),
            ]:
                del link.received[:]
                with mock.patch.object(ApplicationSession, "onMessage"):
                    self.router.process(link, msg)
                (reply,) = link.received
                self.assertIsInstance(reply, message.Error)
                self.assertEqual(reply.error, "wamp.error.invalid_argument")
            self.assertEqual(client.received, [])

            # the link uses the meta API for itself
            with mock.patch.object(self.router._dealer, "processCall") as process_call:
                self.router.process(link, message.Call(7, "wamp.registration.list"))
            process_call.assert_called_once()


class TestRLinkRoleAssignment(unittest.TestCase):
    """
    The role of router-to-router links is only assigned to sessions authenticated with
    WAMP-Cryptosign (#2369).
    """

    def _assign(self, klass, config=None):
        pending = klass(1, TransportDetails(), mock.Mock(), config or {"type": "static"})
        pending._realm = "realm1"
        pending._authid = "node2"
        return pending._assign_principal({"realm": "realm1", "role": "rlink"})

    def test_cryptosign(self):
        config = {"type": "static", "principals": {}}
        self.assertIsNone(self._assign(cryptosign.PendingAuthCryptosign2, config))
        self.assertIsNone(self._assign(cryptosign.PendingAuthCryptosign, config))

    def test_dynamic_authenticator_denied(self):
        for config in [{"type": "dynamic", "authenticator": "a.b"}, {"type": "function", "create": "a.b"}]:
            for klass in [cryptosign.PendingAuthCryptosign2, cryptosign.PendingAuthCryptosign]:
                self.assertIsInstance(self._assign(klass, config), Deny)

    def test_proxy_denied(self):
        config = {"type": "static", "principals": {}}
        for klass in [cryptosign.PendingAuthCryptosign2Proxy, cryptosign.PendingAuthCryptosignProxy]:
            self.assertIsInstance(self._assign(klass, config), Deny)

    def test_anonymous_denied(self):
        for name, expected in [("rlink", Deny), ("frontend", Accept)]:
            pending = anonymous.PendingAuthAnonymous(
                1, TransportDetails(), mock.Mock(), {"type": "static", "role": name}
            )
            self.assertIsInstance(pending.hello("realm1", HelloDetails()), expected)
