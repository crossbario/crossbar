#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
The management shell clients authenticate with WAMP-Cryptosign2 by default (crossbar
#2455): the master's management listener is cryptosign2-only, which removes the node-key
signing oracle on that listener (GHSA-c6c2-36h5-gwm3 / wamp-proto#585). cryptosign2 is
mutual - the client verifies the master's ROUTER proof and returns a 64-byte detached
CLIENT proof signed in-process with the operator key. TLS channel binding follows the
negotiated TLS version: tls-exporter (RFC 9266) on TLS 1.3, tls-unique (RFC 5929) on
TLS <= 1.2, none without a TLS channel ID (#2037).
"""

import binascii
import os
from unittest.mock import Mock

from autobahn.wamp.types import Challenge, ComponentConfig, TransportDetails
from twisted.trial.unittest import TestCase

try:
    import nacl  # noqa
    from nacl import signing

    HAS_CRYPTOSIGN = True
except ImportError:
    HAS_CRYPTOSIGN = False

if HAS_CRYPTOSIGN:
    from autobahn.wamp.cryptosign import (
        CRYPTOSIGN2_LABEL_CLIENT,
        CRYPTOSIGN2_LABEL_ROUTER,
        CryptosignKey,
        cryptosign2_sign,
        cryptosign2_verify,
    )

from crossbar.shell.client import ManagementClientSession, ShellClient


class _ShellCryptosign2Base:
    SESSION = None
    skip = None if HAS_CRYPTOSIGN else "cryptosign (NaCl) not available"

    def setUp(self):
        # the operator key (the shell client key) + the master (router) key
        self.op_key = CryptosignKey.from_bytes(os.urandom(32))
        self.op_pub = binascii.a2b_hex(self.op_key.public_key())
        self.master_sk = signing.SigningKey.generate()
        self.master_pub_hex = binascii.b2a_hex(self.master_sk.verify_key.encode()).decode()

    def _session(self, channel_id, authmethod=None, trustroot=None):
        extra = {"key": self.op_key, "authid": "alice"}
        if authmethod is not None:
            extra["authmethod_cryptosign"] = authmethod
        if trustroot is not None:
            extra["trustroot"] = trustroot
        session = self.SESSION(ComponentConfig("realm1", extra=extra))
        session._transport = Mock(transport_details=TransportDetails(channel_id=channel_id))
        session.join = Mock()
        return session

    def _router_challenge(self, session, channel_binding=None, channel_id=None, master_sk=None, pubkey_hex=None):
        master_sk = master_sk or self.master_sk
        nonce_router = os.urandom(32)
        transcript = dict(
            channel_binding=channel_binding,
            channel_id=channel_id,
            pubkey_router=master_sk.verify_key.encode(),
            pubkey_client=self.op_pub,
            nonce_router=nonce_router,
            nonce_client=session._nonce_client,
            authmethod="cryptosign2",
        )
        sig_r = cryptosign2_sign(master_sk, CRYPTOSIGN2_LABEL_ROUTER, **transcript)
        extra = {
            "nonce": binascii.b2a_hex(nonce_router).decode(),
            "pubkey": pubkey_hex
            if pubkey_hex is not None
            else binascii.b2a_hex(master_sk.verify_key.encode()).decode(),
            "signature": binascii.b2a_hex(sig_r).decode(),
            "channel_binding": channel_binding,
        }
        return Challenge("cryptosign2", extra), transcript

    # -- onConnect ---------------------------------------------------------------

    def test_onconnect_requests_cryptosign2_with_nonce(self):
        session = self._session({})
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign2"])
        self.assertEqual(len(binascii.a2b_hex(kwargs["authextra"]["nonce"])), 32)

    def test_tls13_requests_tls_exporter(self):
        session = self._session({"tls-exporter": os.urandom(32)})
        session.onConnect()
        self.assertEqual(session.join.call_args.kwargs["authextra"].get("channel_binding"), "tls-exporter")

    def test_tls12_requests_tls_unique(self):
        session = self._session({"tls-unique": os.urandom(32)})
        session.onConnect()
        self.assertEqual(session.join.call_args.kwargs["authextra"].get("channel_binding"), "tls-unique")

    def test_no_tls_no_channel_binding(self):
        session = self._session({})
        session.onConnect()
        self.assertIsNone(session.join.call_args.kwargs["authextra"].get("channel_binding", None))

    # -- mutual auth roundtrip ----------------------------------------------------

    def test_roundtrip_no_tls(self):
        session = self._session({})
        session.onConnect()
        challenge, transcript = self._router_challenge(session)
        sig_c = binascii.a2b_hex(self.successResultOf(session.onChallenge(challenge)))
        self.assertEqual(len(sig_c), 64)
        self.assertTrue(
            cryptosign2_verify(signing.VerifyKey(self.op_pub), sig_c, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        )

    def test_roundtrip_tls_exporter(self):
        channel_id = os.urandom(32)
        session = self._session({"tls-exporter": channel_id})
        session.onConnect()
        challenge, transcript = self._router_challenge(session, channel_binding="tls-exporter", channel_id=channel_id)
        sig_c = binascii.a2b_hex(self.successResultOf(session.onChallenge(challenge)))
        self.assertTrue(
            cryptosign2_verify(signing.VerifyKey(self.op_pub), sig_c, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        )

    def test_trustroot_match_accepts(self):
        session = self._session({}, trustroot=self.master_pub_hex)
        session.onConnect()
        challenge, transcript = self._router_challenge(session)
        sig_c = binascii.a2b_hex(self.successResultOf(session.onChallenge(challenge)))
        self.assertTrue(
            cryptosign2_verify(signing.VerifyKey(self.op_pub), sig_c, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        )

    def test_legacy_optin_onconnect(self):
        session = self._session({}, authmethod="cryptosign")
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign"])
        self.assertNotIn("nonce", kwargs["authextra"])


class ManagementClientCryptosign2Tests(_ShellCryptosign2Base, TestCase):
    SESSION = ManagementClientSession

    # ManagementClientSession.onChallenge raises on a bad proof (no swallow)

    def test_tampered_router_proof_aborts(self):
        session = self._session({})
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        sig = bytearray(binascii.a2b_hex(challenge.extra["signature"]))
        sig[0] ^= 0x01
        challenge.extra["signature"] = binascii.b2a_hex(bytes(sig)).decode()
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_trustroot_mismatch_aborts(self):
        other = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        session = self._session({}, trustroot=other)
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_method_mismatch_aborts(self):
        session = self._session({})
        session.onConnect()
        self.assertRaises(
            Exception, session.onChallenge, Challenge("cryptosign", {"challenge": "00" * 32, "channel_binding": None})
        )


class ShellClientCryptosign2Tests(_ShellCryptosign2Base, TestCase):
    SESSION = ShellClient

    # ShellClient.onChallenge swallows exceptions and calls leave() with AUTHENTICATION_FAILED

    def test_tampered_router_proof_leaves(self):
        session = self._session({})
        session.leave = Mock()
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        sig = bytearray(binascii.a2b_hex(challenge.extra["signature"]))
        sig[0] ^= 0x01
        challenge.extra["signature"] = binascii.b2a_hex(bytes(sig)).decode()
        self.assertIsNone(session.onChallenge(challenge))
        session.leave.assert_called_once()
        # ShellClient.onChallenge logs the failure via self.log.failure() before leaving;
        # flush it so trial does not report the (expected) logged error as a test error
        self.flushLoggedErrors()
