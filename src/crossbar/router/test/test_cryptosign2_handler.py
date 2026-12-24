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
    The backend accept side of the proxy->backend connection (crossbar #2458, #2465).

    The identity a proxy forwards in ``proxy_*`` is only as trustworthy as the proxy, so the
    backend runs the full cryptosign2 handshake with the connecting proxy node, and applies
    the forwarded identity only after the proxy has proven possession of a listed key.
    """

    def setUp(self):
        self.proxy_sk = signing.SigningKey.generate()
        self.proxy_pk = self.proxy_sk.verify_key.encode()
        self.proxy_pk_hex = binascii.b2a_hex(self.proxy_pk).decode()

        self.node_sk = signing.SigningKey.generate()
        self.controller = _make_controller(self.node_sk)
        self.realm_container = mock.Mock()
        self.realm_container.get_controller_session.return_value = self.controller
        self.realm_container.has_realm.side_effect = lambda realm: realm == "realm1"
        self.realm_container.has_role.side_effect = lambda realm, role: role == "frontend"
        self.config = {
            "type": "static",
            "principals": {"proxy1": {"authorized_keys": [self.proxy_pk_hex]}},
        }

    def _pending(self, transport_details=None):
        return cryptosign.PendingAuthCryptosign2Proxy(
            1, transport_details or TransportDetails(), self.realm_container, self.config
        )

    def _proxy_authextra(self, **overrides):
        extra = {
            "pubkey": self.proxy_pk_hex,
            "nonce": binascii.b2a_hex(os.urandom(32)).decode(),
            "proxy_realm": "realm1",
            "proxy_authid": "client1",
            "proxy_authrole": "frontend",
            "proxy_authextra": {"foo": 23},
        }
        extra.update(overrides)
        return {k: v for k, v in extra.items() if v is not None}

    def _hello(self, pending, authextra, authid="node-of-proxy"):
        res = pending.hello(
            "realm1", HelloDetails(authmethods=["cryptosign2-proxy"], authid=authid, authextra=authextra)
        )
        return _sync(res) if isinstance(res, defer.Deferred) else res

    def _sign(self, authextra, challenge, sk=None, channel_binding=None, channel_id=None):
        sig = cryptosign2_sign(
            (sk or self.proxy_sk),
            CRYPTOSIGN2_LABEL_CLIENT,
            channel_binding=channel_binding,
            channel_id=channel_id,
            pubkey_router=binascii.a2b_hex(challenge.extra["pubkey"]),
            pubkey_client=self.proxy_pk,
            nonce_router=binascii.a2b_hex(challenge.extra["nonce"]),
            nonce_client=binascii.a2b_hex(authextra["nonce"]),
            authmethod="cryptosign2",
        )
        return binascii.b2a_hex(sig).decode()

    def test_forwarded_identity_after_valid_proof(self):
        pending, authextra = self._pending(), self._proxy_authextra()
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        # the client dispatches on the name of the authmethod it has registered
        self.assertEqual(challenge.method, "cryptosign2-proxy")

        res = pending.authenticate(self._sign(authextra, challenge))
        self.assertIsInstance(res, Accept)
        self.assertEqual((res.realm, res.authid, res.authrole), ("realm1", "client1", "frontend"))
        self.assertEqual(res.authmethod, "cryptosign2-proxy")
        self.assertEqual(res.authextra, {"foo": 23})

    def test_identity_not_assigned_before_proof(self):
        pending = self._pending()
        self.assertIsInstance(self._hello(pending, self._proxy_authextra()), Challenge)
        self.assertNotEqual(pending._authid, "client1")
        self.assertNotEqual(pending._authrole, "frontend")

    def test_answered_by_autobahn_authenticator(self):
        # the actual client side authenticator used by the proxy worker
        from autobahn.wamp.auth import create_authenticator

        authenticator = create_authenticator(
            "cryptosign2-proxy", privkey=binascii.b2a_hex(self.proxy_sk.encode()).decode()
        )
        pending = self._pending()
        challenge = self._hello(pending, dict(self._proxy_authextra(), **authenticator.authextra))
        self.assertIsInstance(challenge, Challenge)
        signature = authenticator.on_challenge(mock.Mock(), challenge)
        if isinstance(signature, defer.Deferred):
            signature = _sync(signature)
        self.assertIsInstance(pending.authenticate(signature), Accept)

    def test_only_transcript_is_signed(self):
        self._hello(self._pending(), self._proxy_authextra())
        procs = [c.args[0] for c in self.controller.call.call_args_list]
        self.assertIn("crossbar.sign_cryptosign2", procs)
        self.assertNotIn("crossbar.sign", procs)

    def test_missing_pubkey_denied(self):
        self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra(pubkey=None)), Deny)

    def test_missing_or_bad_nonce_denied(self):
        self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra(nonce=None)), Deny)
        self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra(nonce="ab" * 16)), Deny)
        self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra(nonce="zz" * 32)), Deny)

    def test_unlisted_pubkey_denied(self):
        other = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        # neither by key alone, nor when claiming the authid of a listed proxy
        for authid in ["node-of-proxy", "proxy1", None]:
            res = self._hello(self._pending(), self._proxy_authextra(pubkey=other), authid=authid)
            self.assertIsInstance(res, Deny)

    def test_unproven_pubkey_denied(self):
        # a listed public key, but the peer does not hold the private key
        pending, authextra = self._pending(), self._proxy_authextra()
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        forged = self._sign(authextra, challenge, sk=signing.SigningKey.generate())
        self.assertIsInstance(pending.authenticate(forged), Deny)

    def test_tampered_proof_denied(self):
        pending, authextra = self._pending(), self._proxy_authextra()
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        sig = bytearray(binascii.a2b_hex(self._sign(authextra, challenge)))
        sig[0] ^= 1
        self.assertIsInstance(pending.authenticate(binascii.b2a_hex(sig).decode()), Deny)

    def test_forwarded_role_or_realm_must_exist(self):
        for override in [{"proxy_authrole": "nope"}, {"proxy_realm": "nope"}]:
            pending, authextra = self._pending(), self._proxy_authextra(**override)
            challenge = self._hello(pending, authextra)
            self.assertIsInstance(challenge, Challenge)
            self.assertIsInstance(pending.authenticate(self._sign(authextra, challenge)), Deny)

    def test_required_channel_binding(self):
        self.config["channel_binding"] = "required"
        self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra()), Deny)

        channel_id = os.urandom(32)
        pending = self._pending(TransportDetails(channel_id={"tls-exporter": channel_id}))
        authextra = self._proxy_authextra(channel_binding="tls-exporter")
        challenge = self._hello(pending, authextra)
        self.assertIsInstance(challenge, Challenge)
        sig = self._sign(authextra, challenge, channel_binding="tls-exporter", channel_id=channel_id)
        self.assertIsInstance(pending.authenticate(sig), Accept)

    def test_denies_missing_authextra(self):
        self.assertIsInstance(self._hello(self._pending(), None), Deny)

    def test_denies_missing_proxy_fields(self):
        for attr in ["proxy_realm", "proxy_authid", "proxy_authrole"]:
            self.assertIsInstance(self._hello(self._pending(), self._proxy_authextra(**{attr: None})), Deny)


@unittest.skipUnless(HAS_CRYPTOSIGN, "cryptosign (NaCl) not available")
class TestPendingAuthCryptosignProxy(unittest.TestCase):
    """
    The legacy variant of the proxy->backend connection (``cryptosign-proxy``) also applies
    the forwarded identity only after the proxy node has answered the challenge (#2465).
    """

    def setUp(self):
        self.proxy_sk = signing.SigningKey.generate()
        self.proxy_pk_hex = binascii.b2a_hex(self.proxy_sk.verify_key.encode()).decode()
        self.realm_container = mock.Mock()
        self.realm_container.has_realm.side_effect = lambda realm: realm == "realm1"
        self.realm_container.has_role.side_effect = lambda realm, role: role in ["frontend", "proxy"]
        principal = {"realm": "realm1", "role": "proxy", "authorized_keys": [self.proxy_pk_hex]}
        self.config = {"type": "static", "principals": {"proxy1": principal}}

    def _pending(self):
        return cryptosign.PendingAuthCryptosignProxy(1, TransportDetails(), self.realm_container, self.config)

    def _hello(self, pending, authid="proxy1", **overrides):
        extra = {
            "pubkey": self.proxy_pk_hex,
            "proxy_realm": "realm1",
            "proxy_authid": "client1",
            "proxy_authrole": "frontend",
            "proxy_authextra": {"foo": 23},
        }
        extra.update(overrides)
        authextra = {k: v for k, v in extra.items() if v is not None}
        res = pending.hello(
            "realm1", HelloDetails(authmethods=["cryptosign-proxy"], authid=authid, authextra=authextra)
        )
        return _sync(res) if isinstance(res, defer.Deferred) else res

    def _sign(self, challenge, sk=None):
        # use the actual client side authenticator of the proxy worker
        from autobahn.wamp.auth import create_authenticator

        privkey = binascii.b2a_hex((sk or self.proxy_sk).encode()).decode()
        session = mock.Mock()
        session._transport.transport_details = TransportDetails(channel_id={})
        return _sync(create_authenticator("cryptosign-proxy", privkey=privkey).on_challenge(session, challenge))

    def test_forwarded_identity_after_valid_proof(self):
        pending = self._pending()
        challenge = self._hello(pending)
        self.assertIsInstance(challenge, Challenge)
        self.assertEqual(challenge.method, "cryptosign-proxy")
        self.assertNotEqual(pending._authid, "client1")
        self.assertNotEqual(pending._authrole, "frontend")

        res = pending.authenticate(self._sign(challenge))
        self.assertIsInstance(res, Accept)
        self.assertEqual((res.realm, res.authid, res.authrole), ("realm1", "client1", "frontend"))
        self.assertEqual(res.authmethod, "cryptosign-proxy")
        self.assertEqual(res.authextra, {"foo": 23})

    def test_unproven_pubkey_denied(self):
        pending = self._pending()
        challenge = self._hello(pending)
        self.assertIsInstance(challenge, Challenge)
        self.assertIsInstance(pending.authenticate(self._sign(challenge, signing.SigningKey.generate())), Deny)
        self.assertIsInstance(pending.authenticate("ab" * 96), Deny)

    def test_unlisted_or_missing_pubkey_denied(self):
        other = binascii.b2a_hex(signing.SigningKey.generate().verify_key.encode()).decode()
        for pubkey in [other, None]:
            for authid in ["proxy1", "unknown", None]:
                self.assertIsInstance(self._hello(self._pending(), authid=authid, pubkey=pubkey), Deny)

    def test_forwarded_role_or_realm_must_exist(self):
        for override in [{"proxy_authrole": "nope"}, {"proxy_realm": "nope"}]:
            pending = self._pending()
            challenge = self._hello(pending, **override)
            self.assertIsInstance(challenge, Challenge)
            self.assertIsInstance(pending.authenticate(self._sign(challenge)), Deny)

    def test_denies_missing_proxy_fields(self):
        for attr in ["proxy_realm", "proxy_authid", "proxy_authrole"]:
            self.assertIsInstance(self._hello(self._pending(), **{attr: None}), Deny)


if __name__ == "__main__":
    unittest.main()
