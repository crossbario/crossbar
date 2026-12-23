#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
The node management uplink authenticates with WAMP-Cryptosign2 by default (crossbar
#2455, leg C3 of the node-key signing-oracle sweep). This removes the legacy cryptosign
node-key signing oracle on the edge->master uplink: the edge verifies the master's proof
over the ROUTER-labeled transcript and returns a 64-byte detached CLIENT proof signed
in-process with the node key (oracle-free - the CLIENT label and the node's own
pubkey_client are forced). Legacy "cryptosign" remains as an explicit migration opt-in.
It also requests TLS channel binding by negotiated TLS version (tls-exporter on 1.3,
tls-unique on <= 1.2; #2037).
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

from crossbar.edge.node.management import NodeManagementSession


class NodeManagementCryptosign2Tests(TestCase):
    """
    WAMP-Cryptosign2 mutual authentication on the edge->master management uplink.
    """

    skip = None if HAS_CRYPTOSIGN else "cryptosign (NaCl) not available"

    def setUp(self):
        # the edge node's own key (the node Ed25519 key, secmod[1])
        self.node_key = CryptosignKey.from_bytes(os.urandom(32))
        self.node_pub = self.node_key.public_key(binary=True)
        self.node_pub_hex = binascii.b2a_hex(self.node_pub).decode()
        # the master's (router) key
        self.master_sk = signing.SigningKey.generate()
        self.master_pub = self.master_sk.verify_key.encode()
        self.master_pub_hex = binascii.b2a_hex(self.master_pub).decode()

    def _session(self, channel_id, authmethod="cryptosign2", trustroot=None):
        node = Mock(secmod={1: self.node_key})
        extra = {"node": node, "authmethod": authmethod}
        if trustroot is not None:
            extra["trustroot"] = trustroot
        session = NodeManagementSession(None, ComponentConfig(None, extra=extra))
        session._transport = Mock(transport_details=TransportDetails(channel_id=channel_id))
        session.join = Mock()
        return session

    def _router_challenge(self, session, channel_binding=None, channel_id=None, master_sk=None, pubkey_hex=None):
        """
        Build the CHALLENGE (with the ROUTER proof) the master would send back to the
        edge, binding the client nonce the edge generated in onConnect and the edge's
        own public key.
        """
        master_sk = master_sk or self.master_sk
        nonce_router = os.urandom(32)
        transcript = dict(
            channel_binding=channel_binding,
            channel_id=channel_id,
            pubkey_router=master_sk.verify_key.encode(),
            pubkey_client=self.node_pub,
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

    def _assert_client_proof(self, session, challenge, transcript):
        """Drive onChallenge and assert the returned CLIENT proof verifies against the node key."""
        d = session.onChallenge(challenge)
        sig_c = binascii.a2b_hex(self.successResultOf(d))
        self.assertEqual(len(sig_c), 64)
        self.assertTrue(
            cryptosign2_verify(signing.VerifyKey(self.node_pub), sig_c, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        )

    # -- onConnect ----------------------------------------------------------------

    def test_onconnect_requests_cryptosign2_with_nonce(self):
        session = self._session({})
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign2"])
        self.assertEqual(kwargs["authextra"]["pubkey"], self.node_pub_hex)
        # the mandatory 32-byte client nonce (hex)
        self.assertEqual(len(binascii.a2b_hex(kwargs["authextra"]["nonce"])), 32)
        self.assertIsNone(kwargs["authextra"].get("channel_binding"))
        self.assertIsNotNone(session._nonce_client)

    def test_onconnect_tls_exporter_binding(self):
        session = self._session({"tls-exporter": os.urandom(32)})
        session.onConnect()
        self.assertEqual(session.join.call_args.kwargs["authextra"]["channel_binding"], "tls-exporter")

    def test_onconnect_tls_unique_binding(self):
        session = self._session({"tls-unique": os.urandom(32)})
        session.onConnect()
        self.assertEqual(session.join.call_args.kwargs["authextra"]["channel_binding"], "tls-unique")

    # -- mutual auth roundtrip ----------------------------------------------------

    def test_roundtrip_no_tls(self):
        session = self._session({})
        session.onConnect()
        challenge, transcript = self._router_challenge(session)
        self._assert_client_proof(session, challenge, transcript)

    def test_roundtrip_tls_exporter(self):
        channel_id = os.urandom(32)
        session = self._session({"tls-exporter": channel_id})
        session.onConnect()
        challenge, transcript = self._router_challenge(session, channel_binding="tls-exporter", channel_id=channel_id)
        self._assert_client_proof(session, challenge, transcript)

    def test_roundtrip_tls_unique(self):
        channel_id = os.urandom(32)
        session = self._session({"tls-unique": channel_id})
        session.onConnect()
        challenge, transcript = self._router_challenge(session, channel_binding="tls-unique", channel_id=channel_id)
        self._assert_client_proof(session, challenge, transcript)

    # -- aborts (the master is authenticated back to the edge) --------------------

    def test_tampered_router_proof_aborts(self):
        session = self._session({})
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        sig = bytearray(binascii.a2b_hex(challenge.extra["signature"]))
        sig[0] ^= 0x01
        challenge.extra["signature"] = binascii.b2a_hex(bytes(sig)).decode()
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_wrong_master_key_aborts(self):
        # the proof is signed by a different key than the pubkey advertised in the CHALLENGE
        session = self._session({})
        session.onConnect()
        other = signing.SigningKey.generate()
        challenge, _ = self._router_challenge(session, master_sk=other, pubkey_hex=self.master_pub_hex)
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_channel_binding_type_mismatch_aborts(self):
        # the edge resolved tls-exporter, but the master confirms no binding -> abort
        channel_id = os.urandom(32)
        session = self._session({"tls-exporter": channel_id})
        session.onConnect()
        challenge, _ = self._router_challenge(session, channel_binding=None, channel_id=None)
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_missing_challenge_field_aborts(self):
        session = self._session({})
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        del challenge.extra["signature"]
        self.assertRaises(Exception, session.onChallenge, challenge)

    def test_method_mismatch_aborts(self):
        # downgrade guard: a cryptosign2 uplink must never sign a legacy cryptosign challenge
        session = self._session({})
        session.onConnect()
        self.assertRaises(
            Exception, session.onChallenge, Challenge("cryptosign", {"challenge": "00" * 32, "channel_binding": None})
        )

    # -- trustroot pin ------------------------------------------------------------

    def test_trustroot_match_accepts(self):
        session = self._session({}, trustroot=self.master_pub_hex)
        session.onConnect()
        challenge, transcript = self._router_challenge(session)
        self._assert_client_proof(session, challenge, transcript)

    def test_trustroot_mismatch_aborts(self):
        other_hex = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        session = self._session({}, trustroot=other_hex)
        session.onConnect()
        challenge, _ = self._router_challenge(session)
        self.assertRaises(Exception, session.onChallenge, challenge)

    # -- legacy migration opt-in --------------------------------------------------

    def test_legacy_optin_onconnect(self):
        session = self._session({}, authmethod="cryptosign")
        session.onConnect()
        kwargs = session.join.call_args.kwargs
        self.assertEqual(kwargs["authmethods"], ["cryptosign"])
        # no client nonce on the legacy path; historical placeholders present
        self.assertNotIn("nonce", kwargs["authextra"])
        self.assertIsNone(kwargs["authextra"].get("challenge"))
        self.assertIsNone(session._nonce_client)

    def test_legacy_optin_signs_challenge(self):
        session = self._session({}, authmethod="cryptosign")
        session.onConnect()
        d = session.onChallenge(Challenge("cryptosign", {"challenge": "00" * 32, "channel_binding": None}))
        # the legacy path signs the challenge with the node key (returns a signature)
        self.assertIsNotNone(self.successResultOf(d))
