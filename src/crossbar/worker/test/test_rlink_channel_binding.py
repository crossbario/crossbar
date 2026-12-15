#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
The remote (connecting) leg of a router-to-router link authenticates with
WAMP-Cryptosign2 (crossbar #2438). It requests the method, contributes a mandatory
client nonce, verifies the router's proof over the ROUTER-labeled transcript (which
authenticates the remote router back to us), and signs the CLIENT-labeled transcript
via the oracle-free node signer. TLS channel binding is requested only on a transport
with a TLS channel ID and bound into the transcript (#2037 / #2360).
"""

import binascii
import os
import unittest
from unittest.mock import Mock, patch

from autobahn.wamp.types import Challenge, ComponentConfig, TransportDetails
from twisted.internet.defer import succeed
from twisted.trial.unittest import TestCase

from crossbar.common.checkconfig import InvalidConfigException

try:
    import nacl  # noqa
    from nacl import signing

    HAS_CRYPTOSIGN = True
except ImportError:
    HAS_CRYPTOSIGN = False

if HAS_CRYPTOSIGN:
    from autobahn.wamp.cryptosign import (
        CRYPTOSIGN2_LABEL_ROUTER,
        cryptosign2_sign,
    )

    from crossbar.worker.rlink import RLinkConfig, RLinkRemoteSession


def _sync(d):
    """Extract the result of a Deferred that has already fired synchronously."""
    out = []
    d.addCallback(out.append)
    assert out, "deferred did not fire synchronously"
    return out[0]


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class RLinkCryptosign2Tests(TestCase):
    def setUp(self):
        # the node's own cryptosign key (what crossbar.get_public_key returns and
        # what the node signer uses as pubkey_client)
        self.node_sk = signing.SigningKey.generate()
        self.node_pk = self.node_sk.verify_key.encode()
        self.node_pk_hex = binascii.b2a_hex(self.node_pk).decode()

        # the remote router's node key (signs the ROUTER proof)
        self.router_sk = signing.SigningKey.generate()
        self.router_pk = self.router_sk.verify_key.encode()
        self.router_pk_hex = binascii.b2a_hex(self.router_pk).decode()

        # the fixed value our mocked node signer returns for the CLIENT proof
        self.client_sig = b"\x11" * 64

    def _session(self, channel_id, trustroot=None, authmethod=None):
        controller = Mock()
        # the router worker's own connection to the node controller: never TLS
        controller._transport.transport_details = TransportDetails(channel_id={})
        controller.get_public_key.return_value = succeed(self.node_pk_hex)
        controller.sign_cryptosign2_client.return_value = succeed(self.client_sig)
        manager = Mock(controller=controller, _controller=controller)

        extra = {"rlink_manager": manager}
        if trustroot is not None:
            extra["trustroot"] = trustroot
        if authmethod is not None:
            extra["authmethod"] = authmethod
        session = RLinkRemoteSession(ComponentConfig("realm1", extra=extra))
        # the rlink's connection to the remote router
        session._transport = Mock(transport_details=TransportDetails(channel_id=channel_id))
        session.join = Mock()
        return session, controller

    def _router_challenge(self, session, channel_id=None, cb_type=None, router_sk=None, nonce_client=None):
        """Build a valid cryptosign2 CHALLENGE carrying the router's proof."""
        router_sk = router_sk or self.router_sk
        router_pk_hex = binascii.b2a_hex(router_sk.verify_key.encode()).decode()
        nonce_router = os.urandom(32)
        transcript = dict(
            channel_binding=cb_type,
            channel_id=channel_id,
            pubkey_router=router_sk.verify_key.encode(),
            pubkey_client=self.node_pk,
            nonce_router=nonce_router,
            nonce_client=nonce_client if nonce_client is not None else session._nonce_client,
            authmethod="cryptosign2",
        )
        sig_router = cryptosign2_sign(router_sk, CRYPTOSIGN2_LABEL_ROUTER, **transcript)
        return Challenge(
            "cryptosign2",
            {
                "nonce": binascii.b2a_hex(nonce_router).decode(),
                "pubkey": router_pk_hex,
                "signature": binascii.b2a_hex(sig_router).decode(),
                "channel_binding": cb_type,
            },
        )

    # --- onConnect: request cryptosign2 + mandatory nonce + channel binding ---------

    def test_onconnect_requests_cryptosign2(self):
        session, _ = self._session({})
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign2"])

    def test_onconnect_sends_mandatory_nonce_and_pubkey(self):
        session, _ = self._session({})
        session.onConnect()
        authextra = session.join.call_args.kwargs["authextra"]
        self.assertEqual(authextra["pubkey"], self.node_pk_hex)
        # a 32-byte client nonce (hex) must be present and match the stored n_c
        self.assertEqual(authextra["nonce"], binascii.b2a_hex(session._nonce_client).decode())
        self.assertEqual(len(session._nonce_client), 32)

    def test_tls_requests_channel_binding(self):
        session, _ = self._session({"tls-unique": os.urandom(32)})
        session.onConnect()
        authextra = session.join.call_args.kwargs["authextra"]
        self.assertEqual(authextra.get("channel_binding"), "tls-unique")

    def test_tls13_requests_tls_exporter(self):
        session, _ = self._session({"tls-exporter": os.urandom(32)})
        session.onConnect()
        authextra = session.join.call_args.kwargs["authextra"]
        self.assertEqual(authextra.get("channel_binding"), "tls-exporter")

    def test_no_tls_no_channel_binding(self):
        session, _ = self._session({})
        session.onConnect()
        authextra = session.join.call_args.kwargs["authextra"]
        self.assertIsNone(authextra.get("channel_binding", None))

    # --- onChallenge: verify router proof, sign client proof ------------------------

    def test_onchallenge_no_tls_roundtrip(self):
        session, controller = self._session({})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None)
        self.assertEqual(_sync(session.onChallenge(challenge)), binascii.b2a_hex(self.client_sig).decode())
        # the node signer is called with the structured transcript (no channel binding)
        transcript = controller.sign_cryptosign2_client.call_args.args[0]
        self.assertIsNone(transcript["channel_binding"])
        self.assertIsNone(transcript["channel_id"])
        self.assertEqual(transcript["pubkey_router"], self.router_pk)
        self.assertEqual(transcript["nonce_client"], session._nonce_client)

    def test_onchallenge_signs_with_own_channel_id(self):
        channel_id = os.urandom(32)
        session, controller = self._session({"tls-unique": channel_id})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=channel_id, cb_type="tls-unique")
        self.assertEqual(_sync(session.onChallenge(challenge)), binascii.b2a_hex(self.client_sig).decode())
        transcript = controller.sign_cryptosign2_client.call_args.args[0]
        self.assertEqual(transcript["channel_binding"], "tls-unique")
        self.assertEqual(transcript["channel_id"], channel_id)

    def test_onchallenge_signs_with_tls_exporter(self):
        channel_id = os.urandom(32)
        session, controller = self._session({"tls-exporter": channel_id})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=channel_id, cb_type="tls-exporter")
        self.assertEqual(_sync(session.onChallenge(challenge)), binascii.b2a_hex(self.client_sig).decode())
        transcript = controller.sign_cryptosign2_client.call_args.args[0]
        self.assertEqual(transcript["channel_binding"], "tls-exporter")

    # --- onChallenge: ABORT conditions ----------------------------------------------

    def test_tampered_router_proof_aborts(self):
        session, controller = self._session({})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None)
        sig = bytearray(binascii.a2b_hex(challenge.extra["signature"]))
        sig[0] ^= 0x01
        challenge.extra["signature"] = binascii.b2a_hex(bytes(sig)).decode()
        self.assertRaises(Exception, session.onChallenge, challenge)
        controller.sign_cryptosign2_client.assert_not_called()

    def test_wrong_router_key_aborts(self):
        # a proof made by a different router key must not verify against the
        # pubkey presented in the CHALLENGE
        session, _ = self._session({})
        session.onConnect()
        other = signing.SigningKey.generate()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None, router_sk=other)
        # advertise a different pubkey than the one that actually signed
        challenge.extra["pubkey"] = self.router_pk_hex
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_channel_binding_type_mismatch_aborts(self):
        # client resolved tls-unique but the router confirms a different type
        channel_id = os.urandom(32)
        session, _ = self._session({"tls-unique": channel_id})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=channel_id, cb_type="tls-exporter")
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_trustroot_mismatch_aborts(self):
        # a configured trustroot pin that does not match the router pubkey aborts
        session, _ = self._session({}, trustroot="cd" * 32)
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None)
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_trustroot_match_accepts(self):
        session, controller = self._session({}, trustroot=self.router_pk_hex)
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None)
        self.assertEqual(_sync(session.onChallenge(challenge)), binascii.b2a_hex(self.client_sig).decode())

    def test_missing_challenge_field_aborts(self):
        session, _ = self._session({})
        session.onConnect()
        challenge = self._router_challenge(session, channel_id=None, cb_type=None)
        del challenge.extra["signature"]
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_wrong_method_aborts(self):
        # with the cryptosign2 default, a legacy cryptosign challenge is unexpected
        session, _ = self._session({})
        session.onConnect()
        self.assertRaises(Exception, session.onChallenge, Challenge("cryptosign", {}))

    # --- legacy cryptosign migration opt-in (authmethod="cryptosign") ---------------

    def test_legacy_opt_in_requests_cryptosign(self):
        session, _ = self._session({}, authmethod="cryptosign")
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign"])
        authextra = kwargs["authextra"]
        # legacy authextra shape: no cryptosign2 client nonce, historical placeholders
        self.assertNotIn("nonce", authextra)
        self.assertIn("challenge", authextra)
        self.assertIn("trustroot", authextra)

    def test_legacy_opt_in_signs_via_sign_challenge(self):
        channel_id = os.urandom(32)
        session, controller = self._session({"tls-unique": channel_id}, authmethod="cryptosign")
        session.onConnect()
        controller.sign_challenge.return_value = "legacy-signature"
        challenge = Challenge("cryptosign", {"challenge": "00" * 32, "channel_binding": "tls-unique"})
        self.assertEqual(session.onChallenge(challenge), "legacy-signature")
        controller.sign_challenge.assert_called_once_with(challenge, channel_id, "tls-unique")

    def test_cryptosign2_default_rejects_legacy_challenge(self):
        # a cryptosign2 connector must not sign a legacy cryptosign challenge
        session, controller = self._session({}, authmethod="cryptosign2")
        session.onConnect()
        self.assertRaises(Exception, session.onChallenge, Challenge("cryptosign", {}))
        controller.sign_challenge.assert_not_called()


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class RLinkConfigAuthmethodTests(unittest.TestCase):
    """RLinkConfig.parse: cryptosign2 default + validated legacy opt-in / trustroot (T4.3)."""

    def _parse(self, **overrides):
        obj = {"realm": "realm1", "transport": {"type": "websocket", "endpoint": {}, "url": "ws://host:1/ws"}}
        obj.update(overrides)
        # check_connecting_transport needs a full personality + transport; the
        # authmethod/trustroot validation under test runs before it, so stub it out
        with patch("crossbar.worker.rlink.check_connecting_transport"):
            return RLinkConfig.parse(Mock(), obj)

    def test_default_authmethod_is_cryptosign2(self):
        self.assertEqual(self._parse().authmethod, "cryptosign2")

    def test_legacy_authmethod_opt_in(self):
        self.assertEqual(self._parse(authmethod="cryptosign").authmethod, "cryptosign")

    def test_rejects_unknown_authmethod(self):
        self.assertRaises(InvalidConfigException, self._parse, authmethod="bogus")

    def test_rejects_bad_trustroot(self):
        self.assertRaises(InvalidConfigException, self._parse, trustroot="not-hex")

    def test_rejects_short_trustroot(self):
        self.assertRaises(InvalidConfigException, self._parse, trustroot="ab" * 16)

    def test_accepts_valid_trustroot(self):
        tr = "ab" * 32
        self.assertEqual(self._parse(trustroot=tr).trustroot, tr)
