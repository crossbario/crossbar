#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import binascii
import os
import unittest
from unittest import mock

from autobahn.wamp.types import Accept, Challenge, Deny, HelloDetails, TransportDetails
from twisted.internet import defer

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
        cryptosign2_digest,
        cryptosign2_sign,
        cryptosign2_verify,
    )

    from crossbar.router.auth import cryptosign


def _sync(d):
    """Extract the result of a Deferred that has already fired synchronously."""
    out = []
    d.addCallback(out.append)
    assert out, "deferred did not fire synchronously"
    return out[0]


def _make_controller(node_sk):
    """
    A faithful mock of the node controller session: it reproduces the real
    ``crossbar.sign_cryptosign2`` behaviour (force ROUTER label + node pubkey +
    authmethod, sign the digest with the node key) and ``crossbar.get_public_key``.
    """
    node_pk = node_sk.verify_key.encode()
    controller = mock.Mock()

    def _call(proc, *args):
        if proc == "crossbar.sign_cryptosign2":
            t = args[0]
            digest = cryptosign2_digest(
                CRYPTOSIGN2_LABEL_ROUTER,
                channel_binding=t.get("channel_binding"),
                channel_id=t.get("channel_id"),
                pubkey_router=node_pk,
                pubkey_client=t["pubkey_client"],
                nonce_router=t["nonce_router"],
                nonce_client=t["nonce_client"],
                authmethod="cryptosign2",
                realm=t.get("realm"),
                authid=t.get("authid"),
                authrole=t.get("authrole"),
            )
            return defer.succeed(node_sk.sign(digest).signature)
        elif proc == "crossbar.get_public_key":
            return defer.succeed(binascii.b2a_hex(node_pk).decode())
        raise AssertionError("unexpected controller procedure {!r}".format(proc))

    controller.call.side_effect = _call
    return controller


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class TestPendingAuthCryptosign2(unittest.TestCase):
    def setUp(self):
        self.client_sk = signing.SigningKey.generate()
        self.pk_client = self.client_sk.verify_key.encode()
        self.pk_client_hex = binascii.b2a_hex(self.pk_client).decode()

        self.node_sk = signing.SigningKey.generate()
        self.node_pk = self.node_sk.verify_key.encode()

        self.controller = _make_controller(self.node_sk)
        self.realm_container = mock.Mock()
        self.realm_container.get_controller_session.return_value = self.controller
        self.realm_container.has_realm.return_value = True
        self.realm_container.has_role.return_value = True

        self.config = {
            "type": "static",
            "principals": {
                "client1": {
                    "authorized_keys": [self.pk_client_hex],
                    "realm": "realm1",
                    "role": "frontend",
                }
            },
        }

    def _pending(self, transport_details=None):
        return cryptosign.PendingAuthCryptosign2(
            1,
            transport_details or TransportDetails(),
            self.realm_container,
            self.config,
        )

    def _authextra(self, **overrides):
        extra = {
            "pubkey": self.pk_client_hex,
            "nonce": binascii.b2a_hex(os.urandom(32)).decode(),
        }
        extra.update(overrides)
        return extra

    def _hello(self, pending, authextra):
        res = pending.hello("realm1", HelloDetails(authmethods=["cryptosign2"], authextra=authextra))
        # hello() returns a Deferred (controller round-trip) on the accept path
        if isinstance(res, defer.Deferred):
            return _sync(res)
        return res

    def _client_transcript(self, authextra, challenge, channel_binding=None, channel_id=None):
        return dict(
            channel_binding=channel_binding,
            channel_id=channel_id,
            pubkey_router=binascii.a2b_hex(challenge.extra["pubkey"]),
            pubkey_client=self.pk_client,
            nonce_router=binascii.a2b_hex(challenge.extra["nonce"]),
            nonce_client=binascii.a2b_hex(authextra["nonce"]),
            authmethod="cryptosign2",
        )

    def test_full_mutual_auth_roundtrip(self):
        pending = self._pending()
        authextra = self._authextra()
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        self.assertEqual(challenge.method, "cryptosign2")
        for k in ("nonce", "pubkey", "signature"):
            self.assertIn(k, challenge.extra)

        transcript = self._client_transcript(authextra, challenge)

        # the client verifies the ROUTER proof (oracle-free: the node key signed its
        # OWN transcript - its nonce + both pubkeys under the router label)
        self.assertTrue(
            cryptosign2_verify(
                self.node_sk.verify_key,
                binascii.a2b_hex(challenge.extra["signature"]),
                CRYPTOSIGN2_LABEL_ROUTER,
                **transcript,
            )
        )

        # the client signs the CLIENT-labeled transcript; the router accepts
        sig_c = cryptosign2_sign(self.client_sk, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        res = pending.authenticate(binascii.b2a_hex(sig_c).decode())
        self.assertIsInstance(res, Accept)

    def test_roundtrip_with_channel_binding(self):
        channel_id = os.urandom(32)
        td = TransportDetails(channel_id={"tls-exporter": channel_id})
        pending = self._pending(td)
        authextra = self._authextra(channel_binding="tls-exporter")
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)

        transcript = self._client_transcript(
            authextra, challenge, channel_binding="tls-exporter", channel_id=channel_id
        )
        sig_c = cryptosign2_sign(self.client_sk, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(sig_c).decode()), Accept)

    def test_oracle_not_used(self):
        # cryptosign2 must NEVER call the unrestricted arbitrary-bytes node signer
        pending = self._pending()
        self._hello(pending, self._authextra())
        called = [c.args[0] for c in self.controller.call.call_args_list]
        self.assertNotIn("crossbar.sign", called)
        self.assertIn("crossbar.sign_cryptosign2", called)

    def test_tampered_client_signature_denied(self):
        pending = self._pending()
        authextra = self._authextra()
        challenge = self._hello(pending, authextra)
        transcript = self._client_transcript(authextra, challenge)
        sig_c = bytearray(cryptosign2_sign(self.client_sk, CRYPTOSIGN2_LABEL_CLIENT, **transcript))
        sig_c[0] ^= 0x01
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(bytes(sig_c)).decode()), Deny)

    def test_reflected_client_signature_denied(self):
        # a signature made under the ROUTER label must not satisfy CLIENT verification
        pending = self._pending()
        authextra = self._authextra()
        challenge = self._hello(pending, authextra)
        transcript = self._client_transcript(authextra, challenge)
        sig_wrong_label = cryptosign2_sign(self.client_sk, CRYPTOSIGN2_LABEL_ROUTER, **transcript)
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(sig_wrong_label).decode()), Deny)

    def test_bad_signature_length_denied(self):
        pending = self._pending()
        self._hello(pending, self._authextra())
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(b"\x00" * 63).decode()), Deny)

    def test_missing_pubkey_denied(self):
        pending = self._pending()
        res = pending.hello("realm1", HelloDetails(authmethods=["cryptosign2"], authextra={"nonce": "00" * 32}))
        self.assertIsInstance(res, Deny)

    def test_missing_nonce_denied(self):
        pending = self._pending()
        res = pending.hello(
            "realm1",
            HelloDetails(authmethods=["cryptosign2"], authextra={"pubkey": self.pk_client_hex}),
        )
        self.assertIsInstance(res, Deny)

    def test_unknown_pubkey_denied(self):
        pending = self._pending()
        other = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        res = self._hello(pending, self._authextra(pubkey=other))
        self.assertIsInstance(res, Deny)

    def _dynamic_pending(self, principal):
        """
        A cryptosign2 pending-auth backed by a (mocked) dynamic authenticator that returns
        ``principal``. This is the master management-uplink shape (crossbar #2455, leg C3).
        """
        pending = cryptosign.PendingAuthCryptosign2(
            1,
            TransportDetails(),
            self.realm_container,
            {
                "type": "dynamic",
                "authenticator": "com.example.authenticate",
                "authenticator-realm": "realm1",
                "authenticator-role": "authenticator",
            },
        )
        # bypass the real authenticator connection/setup
        pending._init_dynamic_authenticator = lambda: defer.succeed(None)
        pending._authenticator = "com.example.authenticate"
        auth_session = mock.Mock()
        auth_session.call.return_value = defer.succeed(principal)
        pending._authenticator_session = auth_session
        return pending

    def test_dynamic_authenticator_roundtrip(self):
        # the dynamic authenticator resolves the principal; the handler then runs the same
        # oracle-free cryptosign2 challenge as the static path
        principal = {"realm": "realm1", "authid": "client1", "role": "frontend", "pubkey": self.pk_client_hex}
        pending = self._dynamic_pending(principal)
        authextra = self._authextra()
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        self.assertEqual(challenge.method, "cryptosign2")
        for k in ("nonce", "pubkey", "signature"):
            self.assertIn(k, challenge.extra)

        transcript = self._client_transcript(authextra, challenge)
        # the client verifies the ROUTER proof (oracle-free), then returns its CLIENT proof
        self.assertTrue(
            cryptosign2_verify(
                self.node_sk.verify_key,
                binascii.a2b_hex(challenge.extra["signature"]),
                CRYPTOSIGN2_LABEL_ROUTER,
                **transcript,
            )
        )
        sig_c = cryptosign2_sign(self.client_sk, CRYPTOSIGN2_LABEL_CLIENT, **transcript)
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(sig_c).decode()), Accept)

    def test_dynamic_authenticator_oracle_not_used(self):
        # the dynamic path must also never call the unrestricted arbitrary-bytes node signer
        principal = {"realm": "realm1", "authid": "client1", "role": "frontend", "pubkey": self.pk_client_hex}
        pending = self._dynamic_pending(principal)
        self._hello(pending, self._authextra())
        called = [c.args[0] for c in self.controller.call.call_args_list]
        self.assertNotIn("crossbar.sign", called)
        self.assertIn("crossbar.sign_cryptosign2", called)

    def test_dynamic_authenticator_pubkey_mismatch_denied(self):
        # SECURITY: the authenticator must not be able to swap in a key other than the one the
        # client proved in HELLO - the handler binds the two and fails closed on mismatch
        other = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        principal = {"realm": "realm1", "authid": "client1", "role": "frontend", "pubkey": other}
        pending = self._dynamic_pending(principal)
        res = self._hello(pending, self._authextra())
        self.assertIsInstance(res, Deny)


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class TestPendingAuthCryptosign2Proxy(unittest.TestCase):
    """
    The backend accept side of the proxy->backend leg (crossbar #2458, leg C4). The frontend
    proxy has already authenticated the real client, so cryptosign2-proxy accepts the backend
    connection from the forwarded proxy_* identity *without issuing a challenge* - the node
    key never signs on this leg (oracle-free; GHSA-c6c2-36h5-gwm3 / wamp-proto#585).
    """

    def setUp(self):
        self.realm_container = mock.Mock()
        self.realm_container.has_realm.return_value = True
        self.realm_container.has_role.return_value = True
        # the proxy handler ignores principals (it accepts from the forwarded proxy_* identity),
        # but the shared static __init__ requires a principals/trustroots key to be present
        self.config = {"type": "static", "principals": {}}

    def _pending(self):
        return cryptosign.PendingAuthCryptosign2Proxy(1, TransportDetails(), self.realm_container, self.config)

    def _proxy_authextra(self, **overrides):
        extra = {"proxy_realm": "realm1", "proxy_authid": "client1", "proxy_authrole": "frontend"}
        extra.update(overrides)
        return extra

    def test_accepts_forwarded_principal_without_challenge(self):
        res = self._pending().hello(
            "realm1", HelloDetails(authmethods=["cryptosign2-proxy"], authextra=self._proxy_authextra())
        )
        self.assertIsInstance(res, Accept)
        self.assertNotIsInstance(res, Challenge)

    def test_denies_missing_authextra(self):
        res = self._pending().hello("realm1", HelloDetails(authmethods=["cryptosign2-proxy"], authextra=None))
        self.assertIsInstance(res, Deny)

    def test_denies_missing_proxy_fields(self):
        # proxy_authrole / proxy_authid missing -> Deny
        res = self._pending().hello(
            "realm1", HelloDetails(authmethods=["cryptosign2-proxy"], authextra={"proxy_realm": "realm1"})
        )
        self.assertIsInstance(res, Deny)


if __name__ == "__main__":
    unittest.main()
