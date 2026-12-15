#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import os
import types
import unittest

import txaio

try:
    import nacl  # noqa
    from nacl.signing import VerifyKey

    HAS_CRYPTOSIGN = True
except ImportError:
    HAS_CRYPTOSIGN = False

if HAS_CRYPTOSIGN:
    from autobahn.wamp.cryptosign import (
        CRYPTOSIGN2_LABEL_CLIENT,
        CRYPTOSIGN2_LABEL_ROUTER,
        CryptosignKey,
        cryptosign2_verify,
    )

    from crossbar.node.controller import NodeController


def _sync(future):
    """Extract the value of a txaio/Twisted future that has already fired."""
    out = []
    txaio.add_callbacks(future, out.append, None)
    assert out, "future did not fire synchronously"
    return out[0]


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class TestSignCryptosign2Client(unittest.TestCase):
    """
    Unit tests for the oracle-free CLIENT-direction node signer
    ``NodeController.sign_cryptosign2_client`` (crossbar #2438, T4.1) used by the
    rlink connecting side. It is the counterpart to ``sign_cryptosign2`` (ROUTER).
    """

    def setUp(self):
        txaio.use_twisted()

        # the node's own cryptosign key (secmod[1]); the signer must fill
        # pubkey_client from THIS key, never from the caller
        self.node_key = CryptosignKey.from_bytes(os.urandom(32))
        self.node_pk = self.node_key.public_key(binary=True)
        self.node_vk = VerifyKey(self.node_pk)

        # the remote router's key (caller-supplied, learned from the CHALLENGE)
        self.router_key = CryptosignKey.from_bytes(os.urandom(32))
        self.router_pk = self.router_key.public_key(binary=True)

        # a minimal stand-in for the NodeController instance: the proc only touches
        # self._node.secmod[1], self.log and self.realm
        self.ctrl = types.SimpleNamespace(
            _node=types.SimpleNamespace(secmod={1: self.node_key}),
            log=txaio.make_logger(),
            realm="realm1",
            # referenced by the proc's log line via hltype(self.sign_cryptosign2_client)
            sign_cryptosign2_client=NodeController.sign_cryptosign2_client,
        )
        # the proc only reads caller/caller_authid/caller_authrole (for logging)
        self.details = types.SimpleNamespace(caller=1, caller_authid="rlink", caller_authrole="rlink")

    def _transcript(self, **overrides):
        t = dict(
            channel_binding=None,
            channel_id=None,
            pubkey_router=self.router_pk,
            nonce_router=os.urandom(32),
            nonce_client=os.urandom(32),
        )
        t.update(overrides)
        return t

    def _sign(self, transcript):
        return _sync(NodeController.sign_cryptosign2_client(self.ctrl, transcript, self.details))

    def _verify_fields(self, transcript):
        # the fields the proof actually binds: pubkey_client is the node key
        return dict(
            channel_binding=transcript.get("channel_binding"),
            channel_id=transcript.get("channel_id"),
            pubkey_router=transcript["pubkey_router"],
            pubkey_client=self.node_pk,
            nonce_router=transcript["nonce_router"],
            nonce_client=transcript["nonce_client"],
            authmethod="cryptosign2",
        )

    def test_produces_valid_client_proof(self):
        t = self._transcript()
        sig = self._sign(t)
        self.assertIsInstance(sig, bytes)
        self.assertEqual(len(sig), 64)
        # verifies under the CLIENT label with the node's OWN pubkey as pubkey_client
        self.assertTrue(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_CLIENT, **self._verify_fields(t)))

    def test_proof_is_client_labeled_not_router(self):
        # domain separation: the client proof must NOT verify under the ROUTER label
        t = self._transcript()
        sig = self._sign(t)
        self.assertFalse(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_ROUTER, **self._verify_fields(t)))

    def test_pubkey_client_is_forced_from_node_key(self):
        # oracle-free: a caller-supplied pubkey_client must be IGNORED - the proof
        # always binds the node's own key, so the node can only ever assert that it
        # itself is the client
        bogus = CryptosignKey.from_bytes(os.urandom(32)).public_key(binary=True)
        t = self._transcript(pubkey_client=bogus)
        sig = self._sign(t)
        # verifies with the node key as pubkey_client ...
        self.assertTrue(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_CLIENT, **self._verify_fields(t)))
        # ... and NOT with the caller's bogus pubkey_client
        fields_bogus = dict(self._verify_fields(t), pubkey_client=bogus)
        self.assertFalse(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_CLIENT, **fields_bogus))

    def test_binds_channel_binding_and_id(self):
        channel_id = os.urandom(32)
        t = self._transcript(channel_binding="tls-exporter", channel_id=channel_id)
        sig = self._sign(t)
        self.assertTrue(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_CLIENT, **self._verify_fields(t)))
        # a different channel_id must break verification
        fields_wrong = dict(self._verify_fields(t), channel_id=os.urandom(32))
        self.assertFalse(cryptosign2_verify(self.node_vk, sig, CRYPTOSIGN2_LABEL_CLIENT, **fields_wrong))


if __name__ == "__main__":
    unittest.main()
