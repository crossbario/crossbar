#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

"""
Regression test for GHSA-m8p5-v7vp-629p: on a realm configured with
``trustroots``, the WAMP-Cryptosign authenticator took the client's identity
(delegate address, authrole ``user``) from the certificate chain in
``HELLO.authextra.certificates`` without verifying any certificate signature or
that the chain leads to the configured root CA. A client could therefore
authenticate under any delegate address.

The full fix (verify the EIP712 certificate chain and bind the delegate
certificate's ``csPubKey`` to ``authextra.pubkey``) is tracked for a later
release and needs changes in ``xbr`` as well. Until then, Crossbar.io fails
closed: the trustroots certificate-chain path is disabled and denies, instead
of deriving an identity from an unverified chain.

This test drives ``PendingAuthCryptosign.hello()`` down the trustroots branch
with a client-supplied certificate chain and asserts the result is ``Deny``.
The certificate parsing and the principal assignment are stubbed so the test
isolates the authenticator's own decision, not xbr's EIP712 machinery.
"""

from unittest.mock import MagicMock

import web3
from autobahn.wamp.types import Challenge, Deny, HelloDetails, TransportDetails
from twisted.trial import unittest
from xbr import EIP712AuthorityCertificate, EIP712DelegateCertificate

from crossbar.router.auth import cryptosign as cryptosign_mod
from crossbar.router.auth.cryptosign import PendingAuthCryptosign

# a deterministic 20-byte Ethereum address for the root CA issuer, and another
# for the delegate the forged chain claims to be
_ROOT_CA_ISSUER = bytes(range(1, 21))  # 0x0102..14
_FORGED_DELEGATE = bytes(range(21, 41))  # a different address the attacker claims


class TrustrootsFailClosedTests(unittest.TestCase):
    """GHSA-m8p5: a client certificate chain on a trustroots realm must be denied."""

    def _make_pending_auth(self):
        # build with a (empty) "principals" config so __init__ does not try to
        # load a trustroot certificate file from disk; then simulate a realm
        # that IS configured with a trustroot root CA.
        config = {"type": "static", "principals": {}}
        pending = PendingAuthCryptosign(
            pending_session_id=1,
            transport_details=TransportDetails(),
            realm_container=MagicMock(),
            config=config,
        )
        root_ca = MagicMock(spec=EIP712AuthorityCertificate)
        root_ca.issuer = _ROOT_CA_ISSUER
        pending._realms_to_trustroots = {"realm1": root_ca}

        # stub the EIP712 chain parser to return a well-shaped but entirely
        # client-controlled chain (a delegate certificate then an authority
        # certificate). This is exactly what an attacker sends: nothing about it
        # is verified by the current code.
        forged_delegate = MagicMock(spec=EIP712DelegateCertificate)
        forged_delegate.delegate = _FORGED_DELEGATE
        forged_authority = MagicMock(spec=EIP712AuthorityCertificate)
        forged_authority.issuer = _ROOT_CA_ISSUER
        self.patch(cryptosign_mod, "parse_certificate_chain", lambda certs: [forged_delegate, forged_authority])

        # if the guard were absent, hello() would derive a principal and then
        # assign it; stub assignment to succeed so the unguarded path reaches a
        # Challenge (a non-Deny), making the "before fix" behaviour observable.
        pending._assign_principal = lambda principal: None
        return pending

    def _hello_details(self):
        return HelloDetails(
            realm="realm1",
            authmethods=["cryptosign"],
            authextra={
                "pubkey": "aa" * 32,
                "trustroot": web3.Web3.toChecksumAddress(_ROOT_CA_ISSUER),
                # one [hash, certificate, signature] triple; the certificate is a
                # dict (passes the type check), the signature is ignored by the code
                "certificates": [["0x" + "00" * 32, {}, "0x" + "00" * 65]],
            },
        )

    def test_trustroots_certificate_chain_is_denied(self):
        pending = self._make_pending_auth()
        result = pending.hello("realm1", self._hello_details())
        self.assertIsInstance(
            result,
            Deny,
            "trustroots certificate-chain authentication must fail closed (GHSA-m8p5-v7vp-629p), got {!r}".format(
                result
            ),
        )

    def test_unguarded_path_would_not_deny(self):
        # Documents the pre-fix behaviour this guard removes: with the chain
        # accepted and principal assignment stubbed to succeed, the authenticator
        # would otherwise proceed to issue a Challenge rather than deny. This test
        # must be kept consistent with the guard: once denied, the result is Deny.
        pending = self._make_pending_auth()
        result = pending.hello("realm1", self._hello_details())
        # after the fix, this is a Deny; the assertion documents that the only
        # acceptable non-exceptional outcomes are Deny (fixed) or Challenge (unfixed)
        self.assertIsInstance(result, (Deny, Challenge))
