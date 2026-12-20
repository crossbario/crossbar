#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import mock
from autobahn.exception import Disconnected
from autobahn.twisted.wamp import ApplicationSession
from autobahn.wamp import message, role
from autobahn.wamp.exception import ProtocolError
from twisted.internet import defer
from twisted.trial import unittest

from crossbar.router.role import RouterRoleStaticAuth
from crossbar.router.router import RouterFactory
from crossbar.router.session import RouterApplicationSession, RouterSessionFactory
from crossbar.worker.types import RouterRealm


class TestDealer(unittest.TestCase):
    """ """

    def setUp(self):
        """
        Setup router and router session factories.
        """

        # create a router factory
        self.router_factory = RouterFactory("node1", "router1", None)

        # start a realm
        self.realm = RouterRealm(None, "realm-001", {"name": "realm1"})
        self.router_factory.start_realm(self.realm)

        # allow everything
        self.router = self.router_factory.get("realm1")
        self.router.add_role(
            RouterRoleStaticAuth(
                self.router,
                "test_role",
                default_permissions={
                    "uri": "com.example.",
                    "match": "prefix",
                    "allow": {
                        "call": True,
                        "register": True,
                        "publish": True,
                        "subscribe": True,
                    },
                },
            )
        )

        # create a router session factory
        self.session_factory = RouterSessionFactory(self.router_factory)

    def tearDown(self):
        pass

    @defer.inlineCallbacks
    def test_outstanding_invoke(self):
        """
        When a call is pending and the callee goes away, it cancels the
        in-flight call
        """
        raise unittest.SkipTest("FIXME: Adjust unit test mocks #1567")

        session = mock.Mock()
        session._realm = "realm1"
        self.router.authorize = mock.Mock(return_value=defer.succeed({"allow": True, "disclose": True}))
        rap = RouterApplicationSession(session, self.router_factory)

        rap.send(message.Hello("realm1", {"caller": role.RoleCallerFeatures()}))
        rap.send(message.Register(1, "foo"))

        # we can retrieve the Registration via
        # session.mock_calls[-1][1][0] if req'd

        # re-set the authorize, as the Deferred from above is already
        # used-up and it gets called again to authorize the Call
        self.router.authorize = mock.Mock(return_value=defer.succeed({"allow": True, "disclose": True}))
        rap.send(message.Call(42, "foo"))

        orig = rap.send
        d = defer.Deferred()

        rap.send(message.Goodbye())

        def wrapper(*args, **kw):
            d.callback(args[0])
            return orig(*args, **kw)

        rap.send = wrapper

        # we can do this *after* the call to send() the Goodbye
        # (above) because it takes a reactor-turn to actually
        # process the cancel/errors etc -- hence the Deferred and
        # yield in this test...

        msg = yield d

        self.assertEqual(42, msg.request)
        self.assertEqual("wamp.error.canceled", msg.error)

    def test_outstanding_invoke_but_caller_gone(self):
        session = mock.Mock()
        outstanding = mock.Mock()
        outstanding.call.request = 1

        # there was a bug where timeout calls were not getting cancelled
        # mock has non-null timeout_call, so we need to set it to None
        outstanding.timeout_call = None
        dealer = self.router._dealer
        dealer.attach(session)

        # All four maps involved in invocation tracking must be updated atomically
        dealer._caller_to_invocations[outstanding.caller] = [outstanding]
        dealer._callee_to_invocations[session] = [outstanding]
        dealer._invocations[outstanding.id] = outstanding
        dealer._invocations_by_call[(outstanding.caller_session_id, outstanding.call.request)] = outstanding
        # pretend we've disconnected already
        outstanding.caller._transport = None

        dealer.detach(session)

        self.assertEqual([], outstanding.mock_calls)

    def test_call_cancel(self):
        messages = []

        def session_send(msg):
            messages.append(msg)

        session = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=True)}

        dealer = self.router._dealer
        dealer.attach(session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(session, message.Call(2, "com.example.my.proc", []))

        invocation_msg = messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        dealer.processCancel(session, message.Cancel(2))

        # we should receive an INTERRUPT from the dealer now -- note
        # that our session is both the caller and the callee in this
        # test, so we'll get an INTERRUPT *and* an ERROR -- in that
        # order.
        interrupt_msg = messages[-2]
        self.assertIsInstance(interrupt_msg, message.Interrupt)
        self.assertEqual(interrupt_msg.request, invocation_msg.request)

        call_error_msg = messages[-1]
        self.assertIsInstance(call_error_msg, message.Error)
        self.assertEqual(message.Call.MESSAGE_TYPE, call_error_msg.request_type)
        self.assertEqual("wamp.error.canceled", call_error_msg.error)

    def test_call_cancel_two_sessions(self):
        """
        this has 2 different session using the same ID (42) for their Call
        requests to confirm we deal with the fact that these IDs are
        only unique per-session properly
        """
        messages = []

        def session_send(msg):
            messages.append(msg)

        session0 = mock.Mock()
        session0._transport.send = session_send
        session0._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=True)}

        session1 = mock.Mock()
        session1._transport.send = session_send
        session1._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=True)}

        dealer = self.router._dealer
        dealer.attach(session0)
        dealer.attach(session1)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session0, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 2)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        # two calls outstanding to the endpoint, both happen to use
        # the same ID (42) which is legal
        dealer.processCall(session0, message.Call(42, "com.example.my.proc", []))

        invocation_msg0 = messages[-1]
        self.assertIsInstance(invocation_msg0, message.Invocation)
        dealer.processCall(session1, message.Call(42, "com.example.my.proc", []))

        invocation_msg1 = messages[-1]
        self.assertIsInstance(invocation_msg1, message.Invocation)

        # now, cancel the first session's call
        dealer.processCancel(
            session0,
            message.Cancel(
                42,
                "kill",
            ),
        )

        # should receive an INTERRUPT from the dealer now (for the
        # correct session only)
        interrupt_msg0 = messages[-1]
        self.assertIsInstance(interrupt_msg0, message.Interrupt)
        self.assertEqual(interrupt_msg0.request, invocation_msg0.request)

        dealer.processInvocationError(
            session0, message.Error(message.Invocation.MESSAGE_TYPE, invocation_msg0.request, "wamp.error.canceled")
        )

    def test_call_cancel_without_callee_support(self):
        last_message = {"1": []}

        def session_send(msg):
            last_message["1"] = msg

        session = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {"callee": role.RoleCalleeFeatures()}

        dealer = self.router._dealer
        dealer.attach(session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = last_message["1"]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(session, message.Call(2, "com.example.my.proc", []))

        invocation_msg = last_message["1"]
        self.assertIsInstance(invocation_msg, message.Invocation)

        dealer.processCancel(session, message.Cancel(2))

        # set message to None to make sure that we get nothing back
        last_message["1"] = None

        # should NOT receive an INTERRUPT from the dealer now
        interrupt_msg = last_message["1"]
        self.assertIsNone(interrupt_msg)

    def test_callee_detach_after_canceled_call_and_caller_gone(self):
        """
        Regression test for #2187 ("silently swallowed RPC calls").

        A canceled in-flight call whose callee does NOT support call canceling
        leaves the invocation tracked (no INTERRUPT is sent for cancel mode
        "skip"). If the caller then leaves, the canceled invocation is orphaned
        on the callee side (its caller-side entry is removed, but the
        callee-side entry is not). When the callee later detaches (e.g. an
        ungraceful TCP drop), detach() must still cleanly drop the registration
        observer - otherwise a "zombie" registration is left behind that
        silently swallows (round-robin) RPC calls and is invisible to the
        registration meta API.

        Before the fix, detach() raised KeyError on the unguarded
        ``self._caller_to_invocations[invoke.caller]`` lookup, aborting before
        ``drop_observer()`` ran.
        """
        messages = []

        def session_send(msg):
            messages.append(msg)

        # callee (e.g. a round-robin agent session) WITHOUT call-canceling support
        callee = mock.Mock()
        callee._transport.send = session_send
        callee._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=False)}

        # a DISTINCT caller (e.g. the API server session)
        caller = mock.Mock()
        caller._transport.send = session_send
        caller._session_roles = {"caller": role.RoleCallerFeatures(call_canceling=True)}

        dealer = self.router._dealer
        dealer.attach(callee)
        dealer.attach(caller)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        # callee registers a shared (round-robin) procedure
        dealer.processRegister(
            callee, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_ROUNDROBIN, 1)
        )
        self.assertIsInstance(messages[-1], message.Registered)

        # caller invokes -> in-flight invocation (caller is not the callee)
        dealer.processCall(caller, message.Call(2, "com.example.my.proc", []))
        self.assertIsInstance(messages[-1], message.Invocation)

        # caller cancels with "skip": the invocation is marked canceled, but
        # since the callee has no call-canceling support no INTERRUPT is sent
        # and the invocation lingers tracked on both sides
        dealer.processCancel(caller, message.Cancel(2, message.Cancel.SKIP))

        # caller goes away first: the canceled invocation is orphaned onto the
        # callee side
        dealer.detach(caller)

        # callee goes away (e.g. ungraceful TCP drop): this must cleanly
        # deregister the callee, leaving no zombie registration behind
        dealer.detach(callee)

        self.assertNotIn(callee, dealer._session_to_registrations)

    def test_callee_detach_when_caller_transport_disconnected(self):
        """
        Regression test for #1850 (Shared registration: Callee is None).

        When a callee detaches with an in-flight invocation whose caller's
        WebSocket/TCP transport has already closed (so ``_transport`` is not
        yet ``None``, but ``_transport.send()`` raises ``Disconnected``),
        ``Dealer.detach()`` must still complete cleanup and drop the callee's
        registrations instead of aborting and leaving a dead callee behind.
        """
        callee_messages = []
        caller_messages = []

        callee = mock.Mock()
        callee._transport.send = callee_messages.append
        callee._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=False)}

        caller = mock.Mock()
        caller._transport.send = caller_messages.append
        caller._session_roles = {"caller": role.RoleCallerFeatures(call_canceling=True)}

        dealer = self.router._dealer
        dealer.attach(callee)
        dealer.attach(caller)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            callee, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_ROUNDROBIN, 1)
        )
        self.assertIsInstance(callee_messages[-1], message.Registered)

        dealer.processCall(caller, message.Call(2, "com.example.my.proc", []))
        self.assertIsInstance(callee_messages[-1], message.Invocation)

        # Simulate caller's underlying protocol closing before Router.detach(caller)
        # has cleared caller._transport
        caller._transport.send = mock.Mock(side_effect=Disconnected("Attempt to send on a closed protocol"))

        dealer.detach(callee)

        self.assertNotIn(callee, dealer._session_to_registrations)
        self.assertNotIn(callee, dealer._callee_to_invocations)

        # Subsequent call from a fresh caller must return no_such_procedure, not hang
        fresh_messages = []
        fresh_caller = mock.Mock()
        fresh_caller._transport.send = fresh_messages.append
        fresh_caller._session_roles = {"caller": role.RoleCallerFeatures()}
        dealer.attach(fresh_caller)
        dealer.processCall(fresh_caller, message.Call(3, "com.example.my.proc", []))
        self.assertIsInstance(fresh_messages[-1], message.Error)
        self.assertEqual("wamp.error.no_such_procedure", fresh_messages[-1].error)

    def test_call_timeout_without_callee_support(self):
        messages = []

        def session_send(msg):
            messages.append(msg)

        session = ApplicationSession()
        session._transport = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {
            "callee": role.RoleCalleeFeatures(call_canceling=False),
            "caller": role.RoleCallerFeatures(call_canceling=True),
        }

        dealer = self.router._dealer
        dealer.attach(session)
        dealer._cancel_timers.call_later = mock.Mock()

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(
            session,
            message.Call(
                2,
                "com.example.my.proc",
                [],
                timeout=1,
            ),
        )

        invocation_msg = messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        # induce a timeout
        # get the last time-out that was added...
        mc = dealer._cancel_timers.call_later.mock_calls[0]
        timeout_fn = mc[1][1]
        # ...and call it
        timeout_fn()
        # callee gets Interrupt (so we shouldn't see one, because it doesn't support)
        # caller gets Error (should see it)
        self.assertTrue(any(isinstance(msg, message.Error) for msg in messages))
        self.assertFalse(any(isinstance(msg, message.Interrupt) for msg in messages))

    def test_call_timeout_without_caller_support(self):
        messages = []

        def session_send(msg):
            messages.append(msg)

        session = ApplicationSession()
        session._transport = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {
            "callee": role.RoleCalleeFeatures(call_canceling=True),
            "caller": role.RoleCallerFeatures(call_canceling=False),
        }

        dealer = self.router._dealer
        dealer.attach(session)
        dealer._cancel_timers.call_later = mock.Mock()

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(
            session,
            message.Call(
                2,
                "com.example.my.proc",
                [],
                timeout=1,
            ),
        )

        invocation_msg = messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        # induce a timeout:
        # get the last time-out that was added...
        mc = dealer._cancel_timers.call_later.mock_calls[0]
        timeout_fn = mc[1][1]
        # ...and call it
        timeout_fn()
        # caller gets Error (shouldn't see it)
        # callee gets Interrupt (should see it)
        self.assertFalse(any(isinstance(msg, message.Error) for msg in messages))
        self.assertTrue(any(isinstance(msg, message.Interrupt) for msg in messages))

    def test_call_timeout_without_callee_or_caller_support(self):
        messages = []

        def session_send(msg):
            messages.append(msg)

        session = ApplicationSession()
        session._transport = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {
            "callee": role.RoleCalleeFeatures(call_canceling=False),
            "caller": role.RoleCallerFeatures(call_canceling=False),
        }

        dealer = self.router._dealer
        dealer.attach(session)
        dealer._cancel_timers.call_later = mock.Mock()

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(
            session,
            message.Call(
                2,
                "com.example.my.proc",
                [],
                timeout=1,
            ),
        )

        invocation_msg = messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        # induce a timeout
        # get the last time-out that was added...
        mc = dealer._cancel_timers.call_later.mock_calls[0]
        timeout_fn = mc[1][1]
        # ...and call it
        timeout_fn()
        # caller gets Error (shouldn't see it)
        # callee gets Interrupt (shouldn't see it)
        self.assertFalse(any(isinstance(msg, message.Error) for msg in messages))
        self.assertFalse(any(isinstance(msg, message.Interrupt) for msg in messages))

    def test_call_timeout_with_callee_and_caller_support(self):
        messages = []

        def session_send(msg):
            messages.append(msg)

        session = ApplicationSession()
        session._transport = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {
            "callee": role.RoleCalleeFeatures(call_canceling=True),
            "caller": role.RoleCallerFeatures(call_canceling=True),
        }

        dealer = self.router._dealer
        dealer.attach(session)
        dealer._cancel_timers.call_later = mock.Mock()

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(
            session,
            message.Call(
                2,
                "com.example.my.proc",
                [],
                timeout=1,
            ),
        )

        invocation_msg = messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        # induce a timeout
        # get the last time-out that was added...
        mc = dealer._cancel_timers.call_later.mock_calls[0]
        timeout_fn = mc[1][1]
        # ...and call it
        timeout_fn()
        # caller gets Error (should see it)
        # callee gets Interrupt (should see it)
        self.assertTrue(any(isinstance(msg, message.Error) for msg in messages))
        self.assertTrue(any(isinstance(msg, message.Interrupt) for msg in messages))

    def test_force_reregister_kick(self):
        """
        Kick an existing registration with force_reregister=True
        """
        raise unittest.SkipTest("FIXME: Adjust unit test mocks #1567")

        session = mock.Mock()
        session._realm = "realm1"
        self.router.authorize = mock.Mock(return_value=defer.succeed({"allow": True, "disclose": True}))
        rap = RouterApplicationSession(session, self.router_factory)

        rap.send(message.Hello("realm1", {"caller": role.RoleCallerFeatures()}))
        rap.send(message.Register(1, "foo"))

        reg_id = session.mock_calls[-1][1][0].registration

        # re-set the authorize, as the Deferred from above is already
        # used-up and it gets called again to authorize the Call
        self.router.authorize = mock.Mock(return_value=defer.succeed({"allow": True, "disclose": True}))

        # re-register the same procedure
        rap.send(message.Register(2, "foo", force_reregister=True))

        # the first procedure with 'reg_id' as the Registration ID
        # should have gotten kicked out
        unregs = [
            call[1][0]
            for call in session.mock_calls
            if call[0] == "onMessage" and isinstance(call[1][0], message.Unregistered)
        ]
        self.assertEqual(1, len(unregs))
        unreg = unregs[0]
        self.assertEqual(0, unreg.request)
        self.assertEqual(reg_id, unreg.registration)

    def test_yield_on_unowned_invocation(self):
        sessionMessages = {"1": None}

        def session1send(msg):
            sessionMessages["1"] = msg

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        session1 = mock.Mock()
        session1._transport.send = session1send
        session2 = mock.Mock()

        dealer = self.router._dealer
        dealer.attach(session1)
        dealer.attach(session2)

        register = message.Register(1, "com.example.some.call", "exact", message.Register.INVOKE_SINGLE, 1)
        dealer.processRegister(session1, register)
        registered = sessionMessages["1"]
        self.assertIsInstance(registered, message.Registered)

        call = message.Call(2, "com.example.some.call", [], {})
        dealer.processCall(session1, call)
        invocation = sessionMessages["1"]
        self.assertIsInstance(invocation, message.Invocation)

        yieldMsg = message.Yield(invocation.request, ["hello"], {})

        # this yield is happening on a different session than the one that
        # just received the invocation
        def yield_from_wrong_session():
            dealer.processYield(session2, yieldMsg)

        self.assertRaises(ProtocolError, yield_from_wrong_session)

    def test_caller_detach_interrupt_cancel_supported(self):
        last_message = {"1": []}

        def session_send(msg):
            last_message["1"] = msg

        session = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=True)}

        caller_session = mock.Mock()

        dealer = self.router._dealer
        dealer.attach(session)
        dealer.attach(caller_session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = last_message["1"]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(caller_session, message.Call(2, "com.example.my.proc", []))

        invocation_msg = last_message["1"]
        self.assertIsInstance(invocation_msg, message.Invocation)

        dealer.detach(caller_session)

        # should receive an INTERRUPT from the dealer now
        interrupt_msg = last_message["1"]
        self.assertIsInstance(interrupt_msg, message.Interrupt)
        self.assertEqual(interrupt_msg.request, invocation_msg.request)

    def test_caller_detach_interrupt_cancel_not_supported(self):
        last_message = {"1": []}

        def session_send(msg):
            last_message["1"] = msg

        session = mock.Mock()
        session._transport.send = session_send
        session._session_roles = {"callee": role.RoleCalleeFeatures()}

        caller_session = mock.Mock()

        dealer = self.router._dealer
        dealer.attach(session)
        dealer.attach(caller_session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        dealer.processRegister(
            session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )

        registered_msg = last_message["1"]
        self.assertIsInstance(registered_msg, message.Registered)

        dealer.processCall(caller_session, message.Call(2, "com.example.my.proc", []))

        invocation_msg = last_message["1"]
        self.assertIsInstance(invocation_msg, message.Invocation)

        dealer.detach(caller_session)

        # reset recorded message to make sure we don't receive anything
        last_message["1"] = None

        # should NOT receive an INTERRUPT from the dealer now because we don't support cancellation
        self.assertIsNone(last_message["1"])

    def test_caller_detach_cleans_up_invocation_tracking_without_cancel_support(self):
        """
        When a caller disconnects during an in-flight RPC, the invocation tracking
        must be cleaned up even if the callee doesn't support call_canceling.
        
        This test verifies the fix for GitHub issue #2133:
        Without the fix, stale invocation data would remain, causing errors when
        the callee later tries to return a result (since caller._transport is None).
        
        The test:
        1. Callee registers a procedure (without call_canceling support)
        2. Caller calls the procedure
        3. Caller disconnects while call is in-flight
        4. Verify invocation tracking is cleaned up (the fix)
        5. Callee returns a result - this should NOT cause an error
        """
        callee_messages = []
        
        def callee_send(msg):
            callee_messages.append(msg)

        # Callee session WITHOUT call_canceling support
        callee_session = mock.Mock()
        callee_session._transport.send = callee_send
        callee_session._session_roles = {"callee": role.RoleCalleeFeatures(call_canceling=False)}

        # Caller session
        caller_session = mock.Mock()
        caller_session._session_id = 12345

        dealer = self.router._dealer
        dealer.attach(callee_session)
        dealer.attach(caller_session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        # 1. Callee registers a procedure
        dealer.processRegister(
            callee_session, message.Register(1, "com.example.my.proc", "exact", message.Register.INVOKE_SINGLE, 1)
        )
        registered_msg = callee_messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        # 2. Caller calls the procedure
        dealer.processCall(caller_session, message.Call(2, "com.example.my.proc", []))
        
        invocation_msg = callee_messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)
        invocation_id = invocation_msg.request

        # Verify invocation is tracked before caller disconnects
        self.assertIn(invocation_id, dealer._invocations)
        self.assertIn(callee_session, dealer._callee_to_invocations)
        
        # 3. Caller disconnects while call is in-flight
        dealer.detach(caller_session)

        # 4. CRITICAL: Verify invocation tracking is cleaned up
        # This is the core assertion that tests the fix for issue #2133
        self.assertNotIn(invocation_id, dealer._invocations,
            "Invocation should be removed from _invocations after caller detach")
        
        # The callee_to_invocations entry should either be removed or empty
        callee_invocations = dealer._callee_to_invocations.get(callee_session, [])
        self.assertEqual(len(callee_invocations), 0,
            "Invocation should be removed from _callee_to_invocations after caller detach")
        
        # 5. Callee returns a result - this should be handled gracefully
        # Before the fix, stale tracking data would cause the code to try to send
        # to caller._transport which is None after disconnect, causing a crash.
        # With the fix, the invocation is already cleaned up, so processYield
        # simply ignores the unknown invocation (returns None).
        yield_msg = message.Yield(invocation_id, args=["result"])
        
        # This should NOT raise any exception - just silently ignore the unknown invocation
        result = dealer.processYield(callee_session, yield_msg)
        self.assertIsNone(result, "processYield should return None for unknown invocation")

    def test_concurrency_with_error(self):
        """
        register a concurrency=2 method, called with errors
        """
        # <Mock name='mock._session_id' id='140330762450256'> <Mock name='mock._authid' id='140330762450480'> <Mock name='mock._authrole' id='140330762450200'>
        raise unittest.SkipTest("FIXME: the mock may be wrong here ..")

        callee_messages = []
        caller_messages = []

        def callee_send(msg):
            callee_messages.append(msg)

        session = mock.Mock()
        session._transport.send = callee_send
        session._session_roles = {"callee": role.RoleCalleeFeatures()}

        def caller_send(msg):
            caller_messages.append(msg)

        caller_session = mock.Mock()
        caller_session._transport.send = caller_send

        dealer = self.router._dealer
        dealer.attach(session)
        dealer.attach(caller_session)

        def authorize(*args, **kwargs):
            return defer.succeed({"allow": True, "disclose": False})

        self.router.authorize = mock.Mock(side_effect=authorize)

        # we register out procedure, with concurrency=1

        dealer.processRegister(
            session,
            message.Register(
                request=1,
                procedure="com.example.my.proc",
                match="exact",
                invoke=message.Register.INVOKE_SINGLE,
                concurrency=1,
            ),
        )

        registered_msg = callee_messages[-1]
        self.assertIsInstance(registered_msg, message.Registered)

        # we have registered our procedure that has concurrency=1
        # and now we call it

        dealer.processCall(caller_session, message.Call(2, "com.example.my.proc", []))

        # we pretend that the call caused an error of some sort
        invocation_msg = callee_messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        error = message.Error(message.Call.MESSAGE_TYPE, invocation_msg.request, "wamp.error.foo")
        dealer.processInvocationError(session, error)

        self.assertEqual(1, len(caller_messages))
        self.assertEqual(
            "wamp.error.foo",
            caller_messages[-1].error,
        )

        # now we call it again, which should work because the
        # previously-outstanding call was resolved with an error
        # (before bug 1105 being fixed this wouldn't work properly)

        dealer.processCall(caller_session, message.Call(3, "com.example.my.proc", ["foo"]))
        invocation_msg = callee_messages[-1]
        self.assertIsInstance(invocation_msg, message.Invocation)

        self.assertEqual(1, len(caller_messages), "got an extra unexpected message")

        yield_msg = message.Yield(invocation_msg.request, args=["a result"])
        dealer.processYield(session, yield_msg)

        result_msg = caller_messages[-1]
        self.assertIsInstance(result_msg, message.Result)
        self.assertEqual(result_msg.args, ["a result"])
