#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import json
from collections.abc import Sequence
from importlib.resources import files
from unittest import mock

import crossbar
from crossbar.common import checkconfig
from crossbar.test import TestCase

_DEFAULT_PERSONALITY_CLASS = crossbar.personalities()["standalone"]


class CheckDictArgsTests(TestCase):
    """
    Tests for L{crossbar.common.checkconfig.check_dict_args}.
    """

    def test_sequence_string(self):
        """
        A Sequence should not imply we accept strings
        """
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            checkconfig.check_dict_args(
                {"foo": (True, [Sequence])}, {"foo": "not really a Sequence"}, "Nice message for the user"
            )
        self.assertEqual(
            "Nice message for the user - invalid type str encountered for attribute 'foo', must be one of (Sequence)",
            str(e.exception),
        )

    def test_sequence_list(self):
        """
        A Sequence should accept list
        """
        checkconfig.check_dict_args(
            {"foo": (True, [Sequence])}, {"foo": ["a", "real", "sequence"]}, "Nice message for the user"
        )
        # should work, with no exceptions

    def test_notDict(self):
        """
        A non-dict passed in as the config will raise a
        L{checkconfig.InvalidConfigException}.
        """
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            checkconfig.check_dict_args({}, [], "msghere")

        self.assertEqual("msghere - invalid type for configuration item - expected dict, got list", str(e.exception))

    def test_wrongType(self):
        """
        The wrong type (as defined in the spec) passed in the config will raise
        a L{checkconfig.InvalidConfigException}.
        """
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            checkconfig.check_dict_args({"foo": (False, [list, set])}, {"foo": {}}, "msghere")

        self.assertEqual(
            ("msghere - invalid type dict encountered for attribute 'foo', must be one of (list, set)"),
            str(e.exception),
        )


class CheckListeningEndpointTlsTests(TestCase):
    """
    Tests for L{crossbar.common.checkconfig.check_listening_endpoint_tls} 'min_version' (#2037).
    """

    _BASE = {"key": "server.key", "certificate": "server.crt"}

    def test_min_version_13_accepted(self):
        checkconfig.check_listening_endpoint_tls({**self._BASE, "min_version": "1.3"})

    def test_min_version_12_accepted(self):
        checkconfig.check_listening_endpoint_tls({**self._BASE, "min_version": "1.2"})

    def test_min_version_invalid_rejected(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_listening_endpoint_tls({**self._BASE, "min_version": "1.1"})


class CheckCryptosignChannelBindingTests(TestCase):
    """
    Tests for 'channel_binding' in L{crossbar.common.checkconfig.check_transport_auth_cryptosign} (#2037).
    """

    _BASE = {"type": "static", "principals": {"alice": {"authorized_keys": ["ab" * 32]}}}

    def test_channel_binding_required_accepted(self):
        checkconfig.check_transport_auth_cryptosign({**self._BASE, "channel_binding": "required"})

    def test_channel_binding_optional_accepted(self):
        checkconfig.check_transport_auth_cryptosign({**self._BASE, "channel_binding": "optional"})

    def test_channel_binding_invalid_rejected(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_transport_auth_cryptosign({**self._BASE, "channel_binding": "sometimes"})


class CheckCryptosign2ProxyTests(TestCase):
    """
    Tests for the ``cryptosign2-proxy`` configuration of a listening transport (#2465).
    """

    _PRINCIPALS = {"proxy1": {"authorized_keys": ["ab" * 32]}}

    def _check(self, config):
        checkconfig.check_transport_auth(None, {"cryptosign2-proxy": config})

    def _assert_rejected(self, config, msg):
        with self.assertRaises(checkconfig.InvalidConfigException) as cm:
            self._check(config)
        self.assertIn(msg, str(cm.exception))

    def test_static_principals_accepted(self):
        self._check({"type": "static", "principals": self._PRINCIPALS})
        self._check({"type": "static", "principals": self._PRINCIPALS, "channel_binding": "required"})

    def test_principals_required(self):
        self._assert_rejected({"type": "static"}, "principals")
        self._assert_rejected({"type": "static", "principals": {}}, "missing or empty attribute 'principals'")
        self._assert_rejected({"type": "static", "trustroots": {}}, "missing or empty attribute 'principals'")

    def test_only_static_accepted(self):
        self._assert_rejected({"type": "dynamic", "authenticator": "com.example.auth"}, "must be 'static'")
        self._assert_rejected({"type": "function", "create": "a.b"}, "must be 'static'")


class CheckContainerTests(TestCase):
    """
    Tests for L{crossbar.common.checkconfig.check_container}.
    """

    def setUp(self):
        self.personality = _DEFAULT_PERSONALITY_CLASS
        return super(TestCase, self).setUp()

    def test_validTemplate_hello(self):
        """
        The config provided by the hello:python template should validate
        successfully.
        """
        config = json.loads("""{
            "type": "container",
            "options": {
                "pythonpath": [".."]
            },
            "components": [
                {
                    "type": "class",
                    "classname": "hello.hello.AppSession",
                    "realm": "realm1",
                    "transport": {
                        "type": "websocket",
                        "endpoint": {
                            "type": "tcp",
                            "host": "127.0.0.1",
                            "port": 8080
                        },
                        "url": "ws://127.0.0.1:8080/ws"
                    }
                }
            ]
        }""")
        self.personality.check_container(self.personality, config)

    def test_extraKeys(self):
        """
        A component with extra keys will fail.
        """
        config = json.loads("""{
            "type": "container",
            "options": {
                "pythonpath": [".."]
            },
            "components": [
                {
                    "type": "class",
                    "classname": "hello.hello.AppSession",
                    "realm": "realm1",
                    "woooooo": "bar",
                    "transport": {
                        "type": "websocket",
                        "endpoint": {
                            "type": "tcp",
                            "host": "127.0.0.1",
                            "port": 8080
                        },
                        "url": "ws://127.0.0.1:8080/ws"
                    }
                }
            ]
        }""")
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            self.personality.check_container(self.personality, config)

        self.assertIn("encountered unknown attribute 'woooooo'", str(e.exception))

    def test_requiredKeys(self):
        """
        A component with missing keys fails.
        """
        config = json.loads("""{
            "type": "container",
            "options": {
                "pythonpath": [".."]
            },
            "components": [
                {
                    "type": "class",
                    "classname": "hello.hello.AppSession",
                    "realm": "realm1"
                }
            ]
        }""")
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            self.personality.check_container(self.personality, config)

        self.assertIn("invalid component configuration - missing mandatory attribute 'transport'", str(e.exception))


class CheckEndpointTests(TestCase):
    """
    check_listening_endpoint and check_connecting_endpoint
    """

    def setUp(self):
        self.personality = _DEFAULT_PERSONALITY_CLASS
        return super(TestCase, self).setUp()

    def test_twisted_client_error(self):
        config = {
            "type": "twisted",
            "client_string": 1000,
        }

        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_connecting_endpoint(self.personality, config)
        self.assertTrue("in Twisted endpoint must be str" in str(ctx.exception))

    def test_twisted_server_error(self):
        config = {
            "type": "twisted",
            "server_string": 1000,
        }

        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_listening_endpoint(self.personality, config)
        self.assertTrue("in Twisted endpoint must be str" in str(ctx.exception))

    def test_twisted_server_missing_arg(self):
        config = {"type": "twisted"}

        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_listening_endpoint(self.personality, config)
        self.assertTrue("mandatory attribute 'server_string'" in str(ctx.exception))

    def test_twisted_client_missing_arg(self):
        config = {"type": "twisted"}

        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_connecting_endpoint(self.personality, config)
        self.assertTrue("mandatory attribute 'client_string'" in str(ctx.exception))


class CheckWebsocketTests(TestCase):
    def setUp(self):
        self.personality = _DEFAULT_PERSONALITY_CLASS
        return super(TestCase, self).setUp()

    def test_tiny_timeout_auto_ping(self):
        options = dict(auto_ping_timeout=12)

        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options(options)

        self.assertTrue("'auto_ping_timeout' is in milliseconds" in str(ctx.exception))

    #
    # WebSocket compression options (#2250). check_websocket_compression() was an
    # empty stub, so malformed compression config was silently accepted. The
    # permissible deflate values mirror autobahn's PerMessageDeflateMixin:
    # window bits 9..15 (plus 0 = "not requested" for request_max_window_bits)
    # and memory level 1..9.
    #

    def test_compression_must_be_dict(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": "nope"}})
        self.assertIn("deflate", str(ctx.exception))

    def test_compression_unknown_codec(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"bogus": {}}})
        self.assertIn("bogus", str(ctx.exception))

    def test_compression_deflate_unknown_attribute(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": {"bogus": 1}}})
        self.assertIn("bogus", str(ctx.exception))

    def test_compression_deflate_bad_attribute_type(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": {"no_context_takeover": "yes"}}})
        self.assertIn("no_context_takeover", str(ctx.exception))

    def test_compression_deflate_bad_max_window_bits(self):
        # 8 is not a permissible deflate window size (9..15)
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": {"max_window_bits": 8}}})
        self.assertIn("max_window_bits", str(ctx.exception))

    def test_compression_deflate_bad_request_max_window_bits(self):
        # 16 is out of range; 0 ("not requested") and 9..15 are the valid values
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": {"request_max_window_bits": 16}}})
        self.assertIn("request_max_window_bits", str(ctx.exception))

    def test_compression_deflate_bad_memory_level(self):
        # 10 is out of range (1..9)
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            checkconfig.check_websocket_options({"compression": {"deflate": {"memory_level": 10}}})
        self.assertIn("memory_level", str(ctx.exception))

    def test_compression_deflate_valid(self):
        # a fully-specified, valid deflate block is accepted
        checkconfig.check_websocket_options(
            {
                "compression": {
                    "deflate": {
                        "request_no_context_takeover": True,
                        "request_max_window_bits": 11,
                        "no_context_takeover": False,
                        "max_window_bits": 15,
                        "memory_level": 4,
                    }
                }
            }
        )

    def test_compression_deflate_request_max_window_bits_zero(self):
        # 0 means "do not request a window size" and must be accepted
        checkconfig.check_websocket_options({"compression": {"deflate": {"request_max_window_bits": 0}}})

    def test_compression_deflate_empty(self):
        # an empty deflate block (all defaults) is valid
        checkconfig.check_websocket_options({"compression": {"deflate": {}}})

    #
    # max_frame_size range validation (#2253). It was type-checked only, so a
    # negative value was accepted — and autobahn only enforces frames with
    # ``0 < maxFramePayloadSize < length``, so a negative value silently
    # DISABLES the limit rather than tightening it.
    #

    def test_max_frame_size_negative_rejected(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_websocket_options({"max_frame_size": -1})

    def test_max_frame_size_over_range_rejected(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_websocket_options({"max_frame_size": 64 * 1024 * 1024 + 1})

    def test_max_frame_size_zero_allowed(self):
        # 0 is the documented "unlimited" spelling
        checkconfig.check_websocket_options({"max_frame_size": 0})

    def test_max_frame_size_positive_allowed(self):
        checkconfig.check_websocket_options({"max_frame_size": 65536})

    def test_max_message_size_zero_allowed(self):
        # 0 is the documented "unlimited" spelling for WebSocket max_message_size
        # and a valid autobahn value; the validator must accept it (#2254).
        checkconfig.check_websocket_options({"max_message_size": 0})

    def test_max_message_size_negative_rejected(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_websocket_options({"max_message_size": -1})


class CheckRealmTests(TestCase):
    """
    Tests for check_router_realm, check_router_realm_role
    """

    def setUp(self):
        self.personality = _DEFAULT_PERSONALITY_CLASS
        return super(TestCase, self).setUp()

    def test_dynamic_authorizer(self):
        config_realm = {"name": "realm1", "roles": [{"name": "dynamic", "authorizer": "com.example.foo"}]}

        self.personality.check_router_realm(self.personality, config_realm)

    def test_static_permissions(self):
        config_realm = {
            "name": "realm1",
            "roles": [
                {
                    "name": "backend",
                    "permissions": [
                        {"uri": "*", "allow": {"publish": True, "subscribe": True, "call": True, "register": True}}
                    ],
                }
            ],
        }

        self.personality.check_router_realm(self.personality, config_realm)

    def test_static_permissions_invalid_uri(self):
        config_realm = {
            "name": "realm1",
            "roles": [
                {
                    "name": "backend",
                    "permissions": [
                        {
                            "uri": "foo bar 666",
                            "allow": {"publish": True, "subscribe": True, "call": True, "register": True},
                        }
                    ],
                }
            ],
        }

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )

    def test_static_permissions_and_authorizer(self):
        config_realm = {
            "name": "realm1",
            "roles": [
                {
                    "name": "backend",
                    "authorizer": "com.example.foo",
                    "permissions": [],
                }
            ],
        }

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )

    def test_static_permissions_isnt_list(self):
        config_realm = {
            "name": "realm1",
            "roles": [
                {
                    "name": "backend",
                    "permissions": {},
                }
            ],
        }

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )

    def test_static_permissions_not_dict(self):
        config_realm = {"name": "realm1", "roles": [{"name": "backend", "permissions": ["not a dict"]}]}

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )

    def test_static_permissions_lacks_uri(self):
        config_realm = {
            "name": "realm1",
            "roles": [
                {
                    "name": "backend",
                    "permissions": [{"allow": {"publish": True, "subscribe": True, "call": True, "register": True}}],
                }
            ],
        }

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )

    def test_static_permissions_uri_not_a_string(self):
        config_realm = {"name": "realm1", "roles": [{"name": "backend", "permissions": [{"uri": {}}]}]}

        self.assertRaises(
            checkconfig.InvalidConfigException,
            self.personality.check_router_realm,
            self.personality,
            config_realm,
        )


class CheckOnion(TestCase):
    def setUp(self):
        self.personality = _DEFAULT_PERSONALITY_CLASS
        return super(TestCase, self).setUp()

    def test_unknown_attr(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_listening_endpoint_onion(
                self.personality,
                {
                    "type": "onion",
                    "foo": 42,
                },
            )
        self.assertIn("unknown attribute", str(ctx.exception))

    def test_success(self):
        self.personality.check_listening_endpoint_onion(
            self.personality,
            {
                "type": "onion",
                "private_key_file": "something",
                "port": 1234,
                "tor_control_endpoint": {
                    "type": "unix",
                    "path": "/dev/null",
                },
            },
        )

    def test_port_wrong_type(self):
        with self.assertRaises(checkconfig.InvalidConfigException) as ctx:
            self.personality.check_listening_endpoint_onion(
                self.personality,
                {
                    "type": "onion",
                    "port": "1234",
                },
            )
        self.assertIn("invalid type", str(ctx.exception))
        self.assertIn("encountered for attribute 'port'", str(ctx.exception))


class CheckRawsocketTests(TestCase):
    """
    RawSocket ``max_message_size`` must be validated over the range the WAMP
    RawSocket protocol can actually negotiate — [512, 16 MB] — not the wider
    [1, 64 MB] shared with WebSocket. A value in the gap passes ``crossbar
    check`` but then makes autobahn's factory ``AssertionError`` at transport
    start (crossbar #2252).
    """

    def test_rejects_below_512(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_rawsocket_options({"max_message_size": 100})

    def test_rejects_just_below_512(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_rawsocket_options({"max_message_size": 511})

    def test_rejects_above_16mb(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_rawsocket_options({"max_message_size": 32000000})

    def test_rejects_just_above_16mb(self):
        with self.assertRaises(checkconfig.InvalidConfigException):
            checkconfig.check_rawsocket_options({"max_message_size": 2**24 + 1})

    def test_accepts_min_512(self):
        # boundary: exactly the RawSocket minimum (2**9) is valid
        checkconfig.check_rawsocket_options({"max_message_size": 512})

    def test_accepts_max_16mb(self):
        # boundary: exactly the RawSocket maximum (2**24) is valid
        checkconfig.check_rawsocket_options({"max_message_size": 2**24})

    def test_websocket_range_unaffected(self):
        # the RawSocket split must not narrow WebSocket, which still allows up to
        # 64 MB (a value invalid for RawSocket but valid for WebSocket).
        checkconfig.check_websocket_options({"max_message_size": 32 * 1024 * 1024})


class CheckRLinkRoleTests(TestCase):
    """
    The authrole of router-to-router links can only be configured as a realm role, and for
    static WAMP-Cryptosign principals on router workers (#2369).
    """

    def _config(self, role="frontend", auth=None, worker_type="router", **worker):
        transport = {
            "type": "rawsocket",
            "endpoint": {"type": "tcp", "port": 8090},
            "auth": auth or {"anonymous": {"type": "static", "role": role}},
        }
        realm = {"name": "realm1", "roles": [{"name": "rlink", "permissions": []}]}
        worker = dict({"type": worker_type, "transports": [transport]}, **worker)
        if worker_type == "router":
            worker["realms"] = [realm]
        return {"version": 2, "workers": [worker]}

    def _principals(self, authmethod, role="rlink"):
        principal = {"realm": "realm1", "role": role, "authorized_keys": ["00" * 32]}
        return {authmethod: {"type": "static", "principals": {"node2": principal}}}

    def _assert_refused(self, config, path):
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            checkconfig.check_reserved_roles(config)
        self.assertIn(path, str(e.exception))

    def test_allowed(self):
        for config in [
            {},
            self._config(),
            self._config(auth=self._principals("cryptosign2")),
            self._config(auth=self._principals("cryptosign")),
        ]:
            checkconfig.check_reserved_roles(config)

    def test_refused_by_check_config(self):
        checkconfig.check_config(_DEFAULT_PERSONALITY_CLASS, self._config())
        with self.assertRaisesRegex(checkconfig.InvalidConfigException, "rlink"):
            checkconfig.check_config(_DEFAULT_PERSONALITY_CLASS, self._config(role="rlink"))

    def test_other_auth_refused(self):
        self._assert_refused(self._config(role="rlink"), "workers[0].transports[0].auth.anonymous.role")
        for authmethod in ["ticket", "cryptosign2-proxy", "cryptosign-proxy"]:
            self._assert_refused(self._config(auth=self._principals(authmethod)), "principals.node2.role")
        trustroots = {"cryptosign": {"type": "static", "trustroots": {"realm1": {"role": "rlink"}}}}
        self._assert_refused(self._config(auth=trustroots), "trustroots.realm1.role")
        for key in ["default-role", "authenticator-role"]:
            self._assert_refused(self._config(auth={"cryptosign2": {"type": "dynamic", key: "rlink"}}), key)

    def test_component_refused(self):
        component = {"type": "class", "classname": "a.B", "realm": "realm1", "role": "rlink"}
        self._assert_refused(self._config(components=[component]), "components[0].role")

    def test_proxy_worker_refused(self):
        config = self._config(auth=self._principals("cryptosign2"), worker_type="proxy")
        self._assert_refused(config, "principals.node2.role")
        config = self._config(worker_type="proxy", routes={"realm1": {"rlink": "backend1"}})
        self._assert_refused(config, "routes.realm1.rlink")


class CheckTrustedRoleTests(TestCase):
    """
    The authrole "trusted" is only for sessions of Crossbar.io itself, and can not be configured (#2370).
    """

    def _worker(self, worker_type="router", auth=None, paths=None, **worker):
        transports = [{"type": "web", "endpoint": {"type": "tcp", "port": 8080}, "paths": paths or {}, "auth": auth}]
        return dict({"type": worker_type, "transports": transports}, **worker)

    def _check(self, **worker):
        # only check the use of roles, not the configuration of the workers
        checkconfig.check_config(mock.Mock(), {"version": 2, "workers": [self._worker(**worker)]})

    def _assert_refused(self, path, **worker):
        with self.assertRaises(checkconfig.InvalidConfigException) as e:
            self._check(**worker)
        self.assertIn(path, str(e.exception))
        self.assertIn('"trusted"', str(e.exception))

    def test_refused(self):
        principal = {"realm": "realm1", "role": "trusted"}
        for path, worker in [
            ("realms[0].roles[0].name", {"realms": [{"name": "realm1", "roles": [{"name": "trusted"}]}]}),
            ("auth.anonymous.role", {"auth": {"anonymous": {"type": "static", "role": "trusted"}}}),
            ("auth.ticket.default-role", {"auth": {"ticket": {"type": "dynamic", "default-role": "trusted"}}}),
            ("principals.joe.role", {"auth": {"ticket": {"type": "static", "principals": {"joe": principal}}}}),
            ("components[0].role", {"components": [{"type": "class", "realm": "realm1", "role": "trusted"}]}),
            ("paths.publish.role", {"paths": {"publish": {"type": "publisher", "role": "trusted"}}}),
            ("paths.app.wamp.authrole", {"paths": {"app": {"type": "wap", "wamp": {"authrole": "trusted"}}}}),
            ("routes.realm1.trusted", {"worker_type": "proxy", "routes": {"realm1": {"trusted": "backend1"}}}),
            (
                "auth.ticket.authenticator-role",
                {"worker_type": "proxy", "auth": {"ticket": {"type": "dynamic", "authenticator-role": "trusted"}}},
            ),
        ]:
            self._assert_refused(path, **worker)

    def test_allowed(self):
        """
        The service session of the router may call a dynamic authenticator (which is the
        default), and the extra configuration of a component is not ours.
        """
        self._check(auth={"ticket": {"type": "dynamic", "authenticator-role": "trusted"}})
        for role in ["trusted", "rlink"]:
            self._check(components=[{"type": "class", "realm": "realm1", "extra": {"role": role}}])

    def test_refused_by_check_config(self):
        component = {"type": "class", "classname": "a.B", "realm": "realm1"}
        config = {"version": 2, "workers": [{"type": "router", "realms": [{"name": "realm1", "roles": []}]}]}
        config["workers"][0]["components"] = [component]
        checkconfig.check_config(_DEFAULT_PERSONALITY_CLASS, config)
        component["role"] = "trusted"
        with self.assertRaisesRegex(checkconfig.InvalidConfigException, "trusted"):
            checkconfig.check_config(_DEFAULT_PERSONALITY_CLASS, config)

    def test_master_node(self):
        """
        The controllers of a master node run in container workers, and are not trusted either.
        """
        with files("crossbar").joinpath("master/node/config.json").open() as f:
            checkconfig.check_config(mock.Mock(), json.load(f))


class CheckAnonymousProxyTests(TestCase):
    """
    The authmethod "anonymous-proxy" can only be used on Unix domain sockets (#2468).
    """

    ENDPOINTS = [
        {"type": "unix", "path": "router.sock"},
        {"type": "tcp", "port": 8080},
        {"type": "tcp", "port": 8080, "interface": "127.0.0.1"},
        {"type": "twisted", "server_string": "unix:router.sock"},
    ]

    def _check(self, transport, location):
        for endpoint in self.ENDPOINTS:
            config = dict(transport, endpoint=endpoint)
            if endpoint["type"] == "unix":
                checkconfig.check_router_transport(_DEFAULT_PERSONALITY_CLASS, config)
            else:
                with self.assertRaises(checkconfig.InvalidConfigException) as e:
                    checkconfig.check_router_transport(_DEFAULT_PERSONALITY_CLASS, config)
                for text in [location, "anonymous-proxy", "cryptosign2-proxy", endpoint["type"]]:
                    self.assertIn(text, str(e.exception))

    def test_transports(self):
        auth = {"auth": {"anonymous-proxy": {"type": "static"}}}
        websocket = dict(auth, type="websocket")
        root = {"/": {"type": "nodeinfo"}}
        nested = {"type": "path", "paths": {"ws": websocket}}
        self._check(dict(auth, type="rawsocket"), "auth")
        self._check(websocket, "auth")
        self._check({"type": "web", "paths": dict(root, ws=websocket)}, "paths.ws.auth")
        self._check({"type": "web", "paths": dict(root, sub=nested)}, "paths.sub.paths.ws.auth")
        self._check({"type": "universal", "rawsocket": auth}, "rawsocket.auth")
        self._check({"type": "universal", "websocket": {"ws": websocket}}, "websocket.ws.auth")
        self._check({"type": "universal", "web": {"paths": dict(root, ws=websocket)}}, "web.paths.ws.auth")

    def test_other_authmethods(self):
        """
        Other methods, also for proxies, can be used on TCP.
        """
        principals = {"proxy1": {"authorized_keys": ["ab" * 32]}}
        auth = {"anonymous": {"type": "static"}, "cryptosign2-proxy": {"type": "static", "principals": principals}}
        for endpoint in self.ENDPOINTS[:2]:
            checkconfig.check_router_transport(
                _DEFAULT_PERSONALITY_CLASS, {"type": "rawsocket", "endpoint": endpoint, "auth": auth}
            )


class FindLegacyCryptosignTests(TestCase):
    """
    Tests for L{crossbar.common.checkconfig.find_legacy_cryptosign} - the
    node-key signing-oracle guard used by the node start command
    (wamp-proto#585 / GHSA-c6c2-36h5-gwm3).
    """

    def test_empty_config(self):
        self.assertEqual(checkconfig.find_legacy_cryptosign({}), [])
        self.assertEqual(checkconfig.find_legacy_cryptosign({"workers": []}), [])

    def test_cryptosign2_only_is_clean(self):
        # a node that offers only cryptosign2 everywhere must produce no findings
        config = {
            "workers": [
                {
                    "type": "router",
                    "id": "r1",
                    "realms": [{"name": "realm1", "rlinks": [{"authmethod": "cryptosign2"}]}],
                    "transports": [{"type": "rawsocket", "auth": {"cryptosign2": {}, "anonymous": {}}}],
                }
            ]
        }
        self.assertEqual(checkconfig.find_legacy_cryptosign(config), [])

    def test_legacy_on_plain_listener(self):
        config = {
            "workers": [
                {"type": "router", "id": "r1", "transports": [{"type": "rawsocket", "auth": {"cryptosign": {}}}]}
            ]
        }
        found = checkconfig.find_legacy_cryptosign(config)
        self.assertEqual(len(found), 1)
        self.assertIn("auth.cryptosign", found[0])

    def test_legacy_on_nested_universal_transport(self):
        # the #585 trap: cryptosign2 on an rlink listener but legacy cryptosign
        # still on the application listener's nested rawsocket + websocket auth
        config = {
            "workers": [
                {
                    "type": "router",
                    "id": "r1",
                    "transports": [
                        {
                            "type": "universal",
                            "rawsocket": {"auth": {"cryptosign": {}}},
                            "websocket": {"ws": {"type": "websocket", "auth": {"cryptosign": {}}}},
                        },
                        {"type": "rawsocket", "auth": {"cryptosign2": {}}},
                    ],
                }
            ]
        }
        found = checkconfig.find_legacy_cryptosign(config)
        self.assertEqual(len(found), 2)
        self.assertTrue(all("cryptosign" in f and "cryptosign2" not in f for f in found))

    def test_legacy_on_nested_web_path(self):
        config = {
            "workers": [
                {
                    "type": "proxy",
                    "id": "p1",
                    "transports": [
                        {"type": "web", "paths": {"/ws": {"type": "websocket", "auth": {"cryptosign-proxy": {}}}}}
                    ],
                }
            ]
        }
        found = checkconfig.find_legacy_cryptosign(config)
        self.assertEqual(len(found), 1)
        self.assertIn("cryptosign-proxy", found[0])

    def test_rlink_legacy_optin(self):
        config = {
            "workers": [
                {
                    "type": "router",
                    "id": "r1",
                    "realms": [
                        {
                            "name": "realm1",
                            "rlinks": [{"authmethod": "cryptosign"}, {"authmethod": "cryptosign2"}],
                        }
                    ],
                    "transports": [{"type": "rawsocket", "auth": {"cryptosign2": {}}}],
                }
            ]
        }
        found = checkconfig.find_legacy_cryptosign(config)
        # only the legacy rlink is flagged, not the cryptosign2 one
        self.assertEqual(len(found), 1)
        self.assertIn("rlinks[0].authmethod=cryptosign", found[0])

    def test_legacy_proxy_connection(self):
        config = {
            "workers": [
                {
                    "type": "proxy",
                    "id": "p1",
                    "connections": {
                        "legacy": {"auth": {"cryptosign-proxy": {}}},
                        # the proxy prefers cryptosign2-proxy, and never signs a legacy challenge then
                        "both": {"auth": {"cryptosign-proxy": {}, "cryptosign2-proxy": {}}},
                        "new": {"auth": {"cryptosign2-proxy": {}}},
                        "uds": {"auth": {"anonymous-proxy": {}}},
                        "none": {},
                    },
                }
            ]
        }
        found = checkconfig.find_legacy_cryptosign(config)
        self.assertEqual(len(found), 1)
        self.assertIn('connections "legacy".auth.cryptosign-proxy', found[0])
