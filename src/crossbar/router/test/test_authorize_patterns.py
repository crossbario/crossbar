#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import itertools
import random
import re
from unittest import mock

from autobahn.wamp import message
from autobahn.wamp.types import PublishOptions
from twisted.internet.defer import succeed
from twisted.trial import unittest

from crossbar.router.role import RouterRoleDynamicAuth, RouterRoleStaticAuth
from crossbar.router.test.test_session_kill import RemoteSessions


def rule(uri, match, allow, **kwargs):
    return dict(
        uri=uri, match=match, allow=dict.fromkeys(["call", "register", "publish", "subscribe"], allow), **kwargs
    )


def matches(uri, match, candidate):
    if match == "prefix":
        return candidate.startswith(uri)
    if match == "wildcard":
        pattern = r"\.".join(re.escape(component) or r"[^\s\.#]+" for component in uri.split("."))
        return re.fullmatch(pattern, candidate) is not None
    return candidate == uri


class TestStaticPatterns(unittest.TestCase):
    """
    A pattern-based subscription or registration is only allowed if the action is allowed for all
    URIs the pattern matches.
    """

    def _allowed(self, rules, uri, match, **kwargs):
        role = RouterRoleStaticAuth(mock.Mock(), "role1", rules, **kwargs)
        role.log = mock.Mock()
        results = {
            role.authorize(mock.Mock(), uri, action, {"match": match})["allow"] for action in ["subscribe", "register"]
        }
        self.assertEqual(len(results), 1)
        return results.pop()

    def _check(self, rules, expected, **kwargs):
        for (uri, match), allowed in expected.items():
            self.assertEqual(self._allowed(rules, uri, match, **kwargs), allowed, (uri, match))

    def test_deny_inside_of_allowed_prefix(self):
        for match in ["exact", "prefix"]:
            self._check(
                [rule("com.", "prefix", True), rule("com.secret", match, False)],
                {
                    ("com.", "prefix"): False,
                    ("com.sec", "prefix"): False,
                    ("com.secret", "prefix"): False,
                    ("com.", "wildcard"): False,
                    (".secret", "wildcard"): False,
                    ("com.public", "prefix"): True,
                    ("com.public.", "wildcard"): True,
                },
            )

    def test_allow_inside_of_denied(self):
        self._check(
            [rule("com.", "prefix", True), rule("com.app.", "prefix", False), rule("com.app.x.", "prefix", True)],
            {
                ("com.", "prefix"): False,
                ("com.app.", "prefix"): False,
                ("com.app.x.", "prefix"): True,
                ("com.app.x.y", "prefix"): True,
                ("com.app.x.", "wildcard"): True,
                ("com.app..y", "wildcard"): False,
            },
        )

    def test_deny_overruled(self):
        # the rule that denies is overruled for all URIs it has in common with the pattern
        self._check(
            [rule("com.", "prefix", True), rule("com.app", "prefix", False), rule("com..x", "wildcard", True)],
            {("com..x", "wildcard"): True, ("com.app", "prefix"): False, ("com..", "wildcard"): False},
        )

    def test_not_more_than_the_rule(self):
        self._check([rule("com.x", "exact", True)], {("com.x", "prefix"): False, ("com.", "wildcard"): False})
        self._check(
            [rule("com..x", "wildcard", True)],
            {
                ("com..x", "wildcard"): True,
                ("com..", "wildcard"): False,
                ("com.", "prefix"): False,
                ("com.a.x", "prefix"): False,
            },
        )
        self._check([rule("com.app", "prefix", True)], {("com.app", "prefix"): True, ("com.ap", "prefix"): False})

    def test_default(self):
        self._check([], {("", "prefix"): False, ("com.", "wildcard"): False})
        self._check([rule("", "prefix", True)], {("", "prefix"): True, ("..", "wildcard"): True})
        allow = rule("", "prefix", True)
        self._check([], {("", "prefix"): True}, default_permissions=allow)
        self._check(
            [rule("com.x", "exact", False)],
            {("", "prefix"): False, ("com.y", "prefix"): True},
            default_permissions=allow,
        )

    def test_only_the_requested_action(self):
        role = RouterRoleStaticAuth(
            mock.Mock(),
            "role1",
            [
                {"uri": "com.", "match": "prefix", "allow": {"subscribe": True, "register": True}},
                {"uri": "com.x", "match": "exact", "allow": {"subscribe": True}},
            ],
        )
        role.log = mock.Mock()
        self.assertTrue(role.authorize(None, "com.", "subscribe", {"match": "prefix"})["allow"])
        for _ in range(3):
            self.assertFalse(role.authorize(None, "com.", "register", {"match": "prefix"})["allow"])

        # the administrator is told once which rule it is
        role.log.warn.assert_called_once()
        self.assertIn("com.x", role.log.warn.call_args.kwargs["rule"])

    def test_cache_and_validate_of_the_rule(self):
        role = RouterRoleStaticAuth(
            mock.Mock(), "role1", [rule("com.", "prefix", True, cache=True, validate={"event": "x"})]
        )
        self.assertEqual(
            role.authorize(None, "com.a", "subscribe", {"match": "prefix"}),
            {"allow": True, "cache": True, "validate": {"event": "x"}},
        )

    def test_exact_unchanged(self):
        role = RouterRoleStaticAuth(
            mock.Mock(), "role1", [rule("com.", "prefix", True), rule("com.x", "exact", False)]
        )
        for options in [None, {}, {"match": "exact"}]:
            self.assertTrue(role.authorize(None, "com.y", "subscribe", options)["allow"])
            self.assertFalse(role.authorize(None, "com.x", "subscribe", options)["allow"])

    def test_same_as_checking_each_uri(self):
        components = ["a", "ab", "b", "abc"]
        candidates = [".".join(c) for n in (1, 2, 3, 4) for c in itertools.product(components + ["x"], repeat=n)]
        rand = random.Random(2)

        def pattern():
            match = rand.choice(["exact", "prefix", "wildcard"])
            parts = [rand.choice(components) for _ in range(rand.randint(1, 3))]
            if match == "wildcard":
                parts = [part if rand.random() < 0.5 else "" for part in parts]
            uri = ".".join(parts)
            if match == "prefix":
                uri = rand.choice(["", uri, uri + "."])
            return uri, match

        allowed = 0
        for _ in range(800):
            rules = [rule(*pattern(), rand.random() < 0.6) for _ in range(rand.randint(1, 6))]
            role = RouterRoleStaticAuth(mock.Mock(), "role1", rules)
            role.log = mock.Mock()
            uri, match = pattern()
            if role.authorize(None, uri, "subscribe", {"match": match})["allow"]:
                allowed += 1
                for candidate in candidates:
                    if matches(uri, match, candidate):
                        self.assertTrue(
                            role.authorize(None, candidate, "subscribe", {})["allow"], (rules, uri, match, candidate)
                        )
        self.assertGreater(allowed, 50)


class TestPatternRequests(RemoteSessions, unittest.TestCase):
    """
    The same with the messages of clients.
    """

    def _request(self, session, msg):
        session.onMessage(msg)
        self.clock.advance(0)
        return self._sent(session)[-1]

    def _add_static_role(self, cache):
        rules = [rule("com.", "prefix", True, cache=cache), rule("com.secret", "exact", False, cache=cache)]
        self.router.add_role(RouterRoleStaticAuth(self.router, "limited", rules))

    def test_no_events_of_denied_topic(self):
        self._add_static_role(cache=False)
        for topic, match in [("com.", "prefix"), ("com.sec", "prefix"), ("com.", "wildcard")]:
            session = self._join(role="limited")
            reply = self._request(session, message.Subscribe(1, topic, match=match))
            self.assertIsInstance(reply, message.Error)
            self.assertEqual(reply.error, "wamp.error.not_authorized")
            self.service.publish("com.secret", options=PublishOptions(acknowledge=True))
            self.clock.advance(1)
            self.assertFalse([msg for msg in self._sent(session) if isinstance(msg, message.Event)])

    def test_no_calls_of_denied_procedure(self):
        self._add_static_role(cache=False)
        callee, caller = self._join(role="limited"), self._join()
        reply = self._request(callee, message.Register(1, "com.", match="prefix"))
        self.assertIsInstance(reply, message.Error)
        self.assertEqual(reply.error, "wamp.error.not_authorized")
        self._request(caller, message.Call(1, "com.secret"))
        self.assertFalse([msg for msg in self._sent(callee) if isinstance(msg, message.Invocation)])

    def test_cache_static(self):
        # the cached result for a URI is not used for a pattern with the same text
        rules = [rule("com.x", "exact", True, cache=True)]
        self.router.add_role(RouterRoleStaticAuth(self.router, "limited", rules))
        session = self._join(role="limited")
        self.assertIsInstance(self._request(session, message.Subscribe(1, "com.x")), message.Subscribed)
        self.assertIsInstance(self._request(session, message.Subscribe(2, "com.x", match="prefix")), message.Error)
        self.assertIsInstance(self._request(session, message.Register(3, "com.x")), message.Registered)
        self.assertIsInstance(self._request(session, message.Register(4, "com.x", match="prefix")), message.Error)

    def test_cache_dynamic(self):
        role = RouterRoleDynamicAuth(self.router, "limited", "com.example.authorize")
        role._session = mock.Mock()
        role._session.call = mock.Mock(
            side_effect=lambda _, details, uri, action, options: succeed(
                {"allow": "match" not in options, "cache": True}
            )
        )
        self.router.add_role(role)
        session = self._join(role="limited")
        self.assertIsInstance(self._request(session, message.Subscribe(1, "com.x")), message.Subscribed)
        self.assertIsInstance(self._request(session, message.Subscribe(2, "com.x", match="prefix")), message.Error)
