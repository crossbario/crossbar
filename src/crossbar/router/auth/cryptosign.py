#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import binascii
import os
from pprint import pformat
from typing import Any, Dict, Optional, Union

import nacl
import txaio
from autobahn import util
from autobahn.util import hlid, hltype, hlval
from autobahn.wamp.cryptosign import CRYPTOSIGN2_LABEL_CLIENT, cryptosign2_verify
from autobahn.wamp.exception import ApplicationError
from autobahn.wamp.message import identify_realm_name_category
from autobahn.wamp.types import Accept, Challenge, Deny, HelloDetails, TransportDetails
from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey
from twisted.internet.defer import Deferred
from xbr import EIP712AuthorityCertificate, parse_certificate_chain

from crossbar.interfaces import IPendingAuth, IRealmContainer
from crossbar.router.auth.pending import PendingAuth

__all__ = (
    "PendingAuthCryptosign",
    "PendingAuthCryptosignProxy",
)


class PendingAuthCryptosign(PendingAuth):
    """
    Pending Cryptosign authentication.
    """

    log = txaio.make_logger()

    AUTHMETHOD = "cryptosign"

    def __init__(
        self,
        pending_session_id: int,
        transport_details: TransportDetails,
        realm_container: IRealmContainer,
        config: Dict[str, Any],
    ):
        super(PendingAuthCryptosign, self).__init__(
            pending_session_id,
            transport_details,
            realm_container,
            config,
        )
        # TLS channel binding (RFC 5056). The transport carries a channel ID map populated by the
        # negotiated TLS version: "tls-exporter" (RFC 9266) on TLS 1.3, "tls-unique" (RFC 5929) on
        # TLS <= 1.2. The actual binding type is the one the client advertises in its HELLO, and the
        # channel ID is selected for that type in hello() (#2037).
        # https://tools.ietf.org/html/rfc5056
        # https://tools.ietf.org/html/rfc5929
        # https://www.rfc-editor.org/rfc/rfc9266.html
        # https://www.ietf.org/proceedings/90/slides/slides-90-uta-0.pdf
        self._channel_id_map = transport_details.channel_id or {}
        self._channel_id: Optional[bytes] = None

        self._verify_key: Optional[VerifyKey] = None
        self._challenge: Optional[bytes] = None
        self._expected_signed_message: Optional[bytes] = None

        # map `pubkey -> authid` from `config['principals']`, this is to allow clients to
        # authenticate without specifying an authid
        self._pubkey_to_authid = None

        # map `realm_name -> trustroot` from `config['trustroots']`
        self._realms_to_trustroots = None

        if self._config["type"] == "static":
            if "principals" in self._config:
                self._pubkey_to_authid = {}
                for authid, principal in self._config.get("principals", {}).items():
                    for pubkey in principal["authorized_keys"]:
                        self._pubkey_to_authid[pubkey] = authid
                self.log.info(
                    "{func} using principals ({pubkeys_cnt} pubkeys loaded)",
                    pubkeys_cnt=hlval(len(self._pubkey_to_authid), color="green"),
                    func=hltype(PendingAuthCryptosign.__init__),
                )
            elif "trustroots" in self._config:
                self._realms_to_trustroots = {}
                for _realm, _trustroot in self._config["trustroots"].items():
                    _realm_category = identify_realm_name_category(_realm)
                    if _realm_category == "standalone":
                        assert self._realm_container.config.extra is not None
                        _trustroot_fn = os.path.join(
                            self._realm_container.config.extra.cbdir, _trustroot["certificate"]
                        )  # noqa
                        self._realms_to_trustroots[_realm] = EIP712AuthorityCertificate.load(_trustroot_fn)
                    elif _realm_category in ["eth", "ens", "reverse_ens"]:
                        assert False, "FIXME-" * 10
                    else:
                        assert False, 'invalid realm name "{}" in static cryptosign configuration'.format(_realm)
            else:
                assert False, (
                    'neither "principals" nor "trustroots" attribute found in static cryptosign configuration'
                )

    def _compute_challenge(self, requested_channel_binding: Optional[str]) -> Dict[str, Any]:
        self._challenge = os.urandom(32)
        if self._channel_id and requested_channel_binding in ("tls-unique", "tls-exporter"):
            self._expected_signed_message = util.xor(self._challenge, self._channel_id)
        else:
            self._expected_signed_message = self._challenge

        extra = {
            "challenge": binascii.b2a_hex(self._challenge).decode(),
            "channel_binding": requested_channel_binding,
        }
        self.log.info(
            "{func}::_compute_challenge(channel_binding={channel_binding})[channel_id={channel_id}] -> extra=\n{extra}",
            func=hltype(self.hello),
            channel_id=hlid("0x" + binascii.b2a_hex(self._channel_id).decode()) if self._channel_id else None,
            channel_binding=hlval('"' + requested_channel_binding + '"')
            if requested_channel_binding is not None
            else None,
            extra=pformat(extra),
        )
        return extra

    def hello(self, realm: str, details: HelloDetails) -> Union[Accept, Deny, Challenge]:
        self.log.info(
            '{func}::hello(realm="{realm}", details.authid="{authid}", details.authrole="{authrole}", '
            'details.authextra="{authextra}")',
            func=hltype(self.hello),
            realm=hlid(realm),
            authid=hlid(details.authid),
            authrole=hlid(details.authrole),
            authextra=details.authextra,
        )

        # the channel binding requested by the client authenticating
        requested_channel_binding = details.authextra.get("channel_binding", None) if details.authextra else None
        # select the channel ID for the binding type the client advertised. The map is populated by
        # the negotiated TLS version, so an advertised type absent from it (e.g. "tls-unique" on a
        # TLS 1.3 transport, where only "tls-exporter" is defined) yields no channel ID and is denied
        # just below: fail closed, never silently authenticate without the requested binding (#2037).
        if requested_channel_binding is not None:
            self._channel_id = self._channel_id_map.get(requested_channel_binding, None)
        if requested_channel_binding is not None and requested_channel_binding not in ["tls-unique", "tls-exporter"]:
            return Deny(message='invalid channel binding type "{}" requested'.format(requested_channel_binding))
        elif requested_channel_binding in ["tls-unique", "tls-exporter"] and not self._channel_id:
            # never authenticate without the channel binding the client requested
            return Deny(
                message='channel binding "{}" requested, but the transport has no TLS channel ID'.format(
                    requested_channel_binding
                )
            )
        else:
            self.log.info(
                "WAMP-cryptosign CHANNEL BINDING requested: channel_binding={channel_binding}, channel_id={channel_id}",
                channel_binding=requested_channel_binding,
                channel_id=self._channel_id,
            )

        # the server may require channel binding (#2037): deny unless the session ends up bound.
        # Binding the credential to the TLS channel is defense in depth against the pre-authentication
        # signing oracle (wamp-proto#585): it raises the bar, but does not by itself close the oracle,
        # since the node signs a client-influenced value; the full fix is the #585 protocol change.
        if self._config.get("channel_binding", "optional") == "required" and not self._channel_id:
            return Deny(
                message='channel binding is "required" in the WAMP-Cryptosign configuration, '
                "but the session is not channel bound"
            )

        # the client-supplied "challenge" the router signs for mutual authentication must be exactly
        # 32 bytes, hex encoded (a random nonce): reject anything else so the node key is not used as
        # a signing oracle over oversized or malformed data (#2037; defense in depth, wamp-proto#585)
        client_challenge = details.authextra.get("challenge", None) if details.authextra else None
        if client_challenge:
            try:
                client_challenge_raw = binascii.a2b_hex(client_challenge)
            except (binascii.Error, ValueError, TypeError):
                return Deny(message="invalid 'challenge' in HELLO.authextra - must be hex encoded")
            if len(client_challenge_raw) != 32:
                return Deny(
                    message="invalid 'challenge' in HELLO.authextra - must be 32 bytes, got {}".format(
                        len(client_challenge_raw)
                    )
                )

        # remember the realm the client requested to join (if any)
        self._realm = realm

        # remember the authid the client wants to identify as (if any)
        self._authid = details.authid

        # get trustroot presented by the client
        client_trustroot = details.authextra.get("trustroot", None) if details.authextra else None
        if client_trustroot:
            client_trustroot_name_category = identify_realm_name_category(client_trustroot)
            if client_trustroot_name_category not in ["eth", "ens", "reverse_ens"]:
                return Deny(message='invalid client trustroot "{}" provided'.format(client_trustroot))
            self.log.info(
                '{func} using client trustroot {trustroot_name_category} "{trustroot}" from client HELLO',
                trustroot=hlid(client_trustroot),
                trustroot_name_category=hlval(client_trustroot_name_category, color="green"),
                func=hltype(self.hello),
            )

        # get certificates presented by the client
        client_certificates = details.authextra.get("certificates", None) if details.authextra else None
        if client_certificates:
            if not isinstance(client_certificates, list):
                return Deny(message="invalid type {} for client certificates".format(type(client_certificates)))
            for cc_i, cc_and_sig in enumerate(client_certificates):
                cc_hash, cc, cc_sig = cc_and_sig
                if not isinstance(cc, dict):
                    return Deny(
                        message="invalid type {} for certificate {} in client certificates".format(type(cc), cc_i)
                    )
            client_certificates = parse_certificate_chain(client_certificates)
            self.log.info(
                "{func} using {cnt_cc} client certificates from client HELLO:\n{client_certificates}",
                cnt_cc=hlval(len(client_certificates), color="green"),
                client_certificates=client_certificates,
                func=hltype(self.hello),
            )

        if self._config["type"] == "static":
            self._authprovider = "static"

            # get client's pubkey, if it was provided in authextra
            pubkey = None
            if details.authextra and "pubkey" in details.authextra:
                pubkey = details.authextra["pubkey"]

            # use trustroots configured (if trustroots are indeed configured and the client provided
            # a certificate chain to verify)
            if client_certificates and realm in self._realms_to_trustroots:
                # SECURITY (GHSA-m8p5-v7vp-629p, CWE-290/295/347): the certificate chain below is
                # NOT cryptographically verified - the per-certificate signatures (`cc_sig`) are
                # dropped, xbr.parse_certificate_chain()'s chain-rule checks are disabled, and the
                # delegate certificate's `csPubKey` is never bound to `authextra.pubkey`. Deriving an
                # identity from it lets any client authenticate as any delegate address. Until the
                # chain is actually verified (EIP712 signature + chain-to-root checks in xbr, plus
                # binding csPubKey to the proven key - tracked for a later release), fail closed:
                # refuse trustroots certificate-chain authentication rather than trust an unverified
                # chain. Channel binding does not mitigate this: the client legitimately proves its
                # own key; the forgery is in the identity the unverified chain claims for that key.
                return Deny(
                    message="trustroots certificate-chain authentication is disabled pending full "
                    "certificate-chain verification (GHSA-m8p5-v7vp-629p)"
                )

            # use static principal database from configuration
            elif "principals" in self._config:
                # if the client provides its public key, that's enough to identify,
                # and we can infer the authid from that. BUT: that requires that
                # there is a 1:1 relation between authids and pubkeys !! see below (*)
                if self._authid is None:
                    if pubkey:
                        # we do a naive search, but that is ok, since "static mode" is from
                        # node configuration, and won't contain a lot principals anyway
                        for _authid, _principal in self._config.get("principals", {}).items():
                            if pubkey in _principal["authorized_keys"]:
                                # (*): this is necessary to detect multiple authid's having the same pubkey
                                # in which case we couldn't reliably map the authid from the pubkey
                                if self._authid is None:
                                    self._authid = _authid
                                else:
                                    return Deny(
                                        message="cannot infer client identity from pubkey: multiple authids "
                                        "in principal database have this pubkey"
                                    )
                        if self._authid is None:
                            return Deny(
                                message="cannot identify client: no authid requested and no principal found "
                                "for provided extra.pubkey"
                            )
                    else:
                        return Deny(message="cannot identify client: no authid requested and no extra.pubkey provided")

                principals = self._config.get("principals", {})
                if self._authid in principals:
                    principal = principals[self._authid]
                    if pubkey and (pubkey not in principal["authorized_keys"]):
                        self.log.warn(
                            'extra.pubkey {pubkey} provided does not match any one of authorized_keys for the principal [func="{func}"]:\n{principals}',
                            func=hltype(self.hello),
                            realm=hlid(realm),
                            authid=hlid(details.authid),
                            pubkey=hlval(pubkey),
                            principals=pformat(principals),
                        )
                        return Deny(
                            message="extra.pubkey provided does not match any one of authorized_keys for the principal"
                        )
                else:
                    self.log.warn(
                        'no principal with authid "{authid}" exists in principals for realm "{realm}" [func="{func}"]:\n{principals}',
                        func=hltype(self.hello),
                        realm=hlid(realm),
                        authid=hlid(self._authid),
                        principals=pformat(principals),
                    )
                    return Deny(message='no principal with authid "{}" exists'.format(self._authid))

            # neither "principals" nor "trustroots" configured
            else:
                return Deny(
                    message='neither "principals", nor "trustroots" configured (and client certificates provided)'
                )

            error = self._assign_principal(principal)
            if error:
                return error

            self._verify_key = VerifyKey(pubkey, encoder=nacl.encoding.HexEncoder)

            extra = self._compute_challenge(requested_channel_binding)

            if "challenge" in details.authextra and details.authextra["challenge"]:
                challenge_raw = binascii.a2b_hex(details.authextra["challenge"])
                if requested_channel_binding in ("tls-unique", "tls-exporter"):
                    data = util.xor(challenge_raw, self._channel_id)
                else:
                    data = challenge_raw

                # sign the client challenge with our node private Ed25519 key on node controller
                signature_d = self._realm_container.get_controller_session().call("crossbar.sign", data)

                def _on_sign_ok(signature):
                    # return the concatenation of the signature and the message signed (96 bytes)
                    extra["signature"] = binascii.b2a_hex(signature).decode() + binascii.b2a_hex(data).decode()

                signature_d.addCallback(_on_sign_ok)

                # get node public key from node controller
                pubkey_d = self._realm_container.get_controller_session().call("crossbar.get_public_key")

                def _on_pubkey_ok(pubkey):
                    # return router public key
                    extra["pubkey"] = pubkey

                pubkey_d.addCallback(_on_pubkey_ok)

                # FIXME: add router certificate
                # FIXME: add router trustroot

                d = txaio.gather([signature_d, pubkey_d])

                def _on_final(_):
                    return Challenge(self._authmethod, extra)

                d.addCallback(_on_final)
                return d

            else:
                return Challenge(self._authmethod, extra)

        elif self._config["type"] == "dynamic":
            self._authprovider = "dynamic"

            d = Deferred()

            d1 = txaio.as_future(self._init_dynamic_authenticator)

            def initialized(error=None):
                if error:
                    d.errback(error)
                    return

                self._session_details["authmethod"] = self._authmethod  # from AUTHMETHOD, via base
                self._session_details["authid"] = details.authid
                self._session_details["authrole"] = details.authrole
                self._session_details["authextra"] = details.authextra

                self.log.debug(
                    'Calling dynamic authenticator [proc="{proc}", realm="{realm}", session={session}, authid="{authid}", authrole="{authrole}"]',
                    proc=self._authenticator,
                    realm=self._authenticator_session._realm,
                    session=self._authenticator_session._session_id,
                    authid=self._authenticator_session._authid,
                    authrole=self._authenticator_session._authrole,
                )

                assert self._authenticator_session is not None
                d2 = self._authenticator_session.call(
                    self._authenticator, realm, details.authid, self._session_details
                )

                def on_authenticate_ok(principal):
                    self.log.debug(
                        '{klass}.hello(realm="{realm}", details={details}) -> on_authenticate_ok(principal={principal})',
                        klass=self.__class__.__name__,
                        realm=realm,
                        details=details,
                        principal=principal,
                    )
                    _error = self._assign_principal(principal)
                    if _error:
                        d.callback(_error)
                        return

                    self._verify_key = VerifyKey(principal["pubkey"], encoder=nacl.encoding.HexEncoder)

                    extra = self._compute_challenge(requested_channel_binding)
                    challenge = Challenge(self._authmethod, extra)
                    d.callback(challenge)

                def on_authenticate_error(_error):
                    self.log.debug(
                        '{klass}.hello(realm="{realm}", details={details}) -> on_authenticate_error(error={error})',
                        klass=self.__class__.__name__,
                        realm=realm,
                        details=details,
                        error=_error,
                    )
                    try:
                        d.callback(self._marshal_dynamic_authenticator_error(_error))
                    except:
                        self.log.failure()
                        d.callback(_error)

                d2.addCallbacks(on_authenticate_ok, on_authenticate_error)
                return d2

            def initialized_error(fail):
                self.log.failure("Internal error (3): {log_failure.value}", failure=fail)
                d.errback(fail)

            d1.addCallbacks(initialized, initialized_error)

            return d

        elif self._config["type"] == "function":
            self._authprovider = "function"

            init_d = txaio.as_future(self._init_function_authenticator)

            def init(_error):
                if _error:
                    return _error

                self._session_details["authmethod"] = self._authmethod  # from AUTHMETHOD, via base
                self._session_details["authid"] = details.authid
                self._session_details["authrole"] = details.authrole
                self._session_details["authextra"] = details.authextra

                auth_d = txaio.as_future(self._authenticator, realm, details.authid, self._session_details)

                def on_authenticate_ok(principal):
                    self.log.debug(
                        '{klass}.hello(realm="{realm}", details={details}) -> on_authenticate_ok(principal={principal})',
                        klass=self.__class__.__name__,
                        realm=realm,
                        details=details,
                        principal=principal,
                    )
                    _error = self._assign_principal(principal)
                    if _error:
                        return _error

                    self._verify_key = VerifyKey(principal["pubkey"], encoder=nacl.encoding.HexEncoder)

                    _extra = self._compute_challenge(requested_channel_binding)
                    return Challenge(self._authmethod, _extra)

                def on_authenticate_error(err):
                    self.log.warn(
                        '{klass}.hello(realm="{realm}", details={details}) -> on_authenticate_error(err={err})',
                        klass=self.__class__.__name__,
                        realm=realm,
                        details=details,
                        err=err,
                    )
                    try:
                        return self._marshal_dynamic_authenticator_error(err)
                    except Exception as e:
                        _error = ApplicationError.AUTHENTICATION_FAILED
                        message = "marshalling of function-based authenticator error return failed: {}".format(e)
                        self.log.warn("{klass}.hello.on_authenticate_error() - {msg}", msg=message)
                        return Deny(_error, message)

                auth_d.addCallbacks(on_authenticate_ok, on_authenticate_error)
                return auth_d

            init_d.addBoth(init)
            return init_d

        else:
            # should not arrive here, as config errors should be caught earlier
            return Deny(
                message='invalid authentication configuration (authentication type "{}" is unknown)'.format(
                    self._config["type"]
                )
            )

    def authenticate(self, signature: str) -> Union[Accept, Deny]:
        """
        Verify the signed message sent by the client. With WAMP-cryptosign, this must be 96 bytes (as a string
        in HEX encoding): the concatenation of the Ed25519 signature (64 bytes) and the 32 bytes we sent
        as a challenge previously, XORed with the 32 bytes transport channel ID (if available).
        """
        try:
            if not isinstance(signature, str):
                return Deny(message="invalid type {} for signed message".format(type(signature)))

            try:
                signed_message = binascii.a2b_hex(signature)
            except TypeError:
                return Deny(message="signed message is invalid (not a HEX encoded string)")

            if len(signed_message) != 96:
                return Deny(
                    message="signed message has invalid length (was {}, but should have been 96)".format(
                        len(signed_message)
                    )
                )

            # now verify the signed message versus the client public key
            assert self._verify_key
            try:
                message = self._verify_key.verify(signed_message)
            except BadSignatureError:
                return Deny(message="signed message has invalid signature")

            # and check that the message signed by the client is really what we expect
            assert self._expected_signed_message
            if message != self._expected_signed_message:
                return Deny(
                    message="message signed is bogus [got 0x{}, expected 0x{}]".format(
                        binascii.b2a_hex(message).decode(), binascii.b2a_hex(self._expected_signed_message).decode()
                    )
                )

            # signature was valid _and_ the message that was signed is equal to
            # what we expected => accept the client
            return self._accept()

        # should not arrive here, but who knows
        except Exception as e:
            self.log.failure()
            return Deny(message="INTERNAL ERROR ({})".format(e))


class PendingAuthCryptosignProxy(PendingAuthCryptosign):
    """
    Pending Cryptosign authentication with additions for proxy
    """

    log = txaio.make_logger()
    AUTHMETHOD = "cryptosign-proxy"

    def hello(self, realm, details):
        self.log.debug(
            "{klass}.hello(realm={realm}, details={details}) ...",
            klass=self.__class__.__name__,
            realm=realm,
            details=details,
        )
        if not details.authextra:
            return Deny(message="missing required details.authextra")
        for attr in ["proxy_authid", "proxy_authrole", "proxy_realm"]:
            if attr not in details.authextra:
                return Deny(message="missing required attribute {} in details.authextra".format(attr))

        if details.authrole is None:
            details.authrole = details.authextra.get("proxy_authrole", None)
        if details.authid is None:
            details.authid = details.authextra.get("proxy_authid", None)

        # with authenticators of type "*-proxy", the principal returned in authenticating the
        # incoming backend connection is ignored ..
        f = txaio.as_future(super(PendingAuthCryptosignProxy, self).hello, realm, details)

        def assign(res):
            if isinstance(res, Deny):
                return res

            # the incoming backend connection from the proxy frontend is authenticated as the principal
            # the frontend proxy has _already_ authenticated the actual client (before even connecting and
            # authenticating to the backend here)
            principal = {
                "realm": details.authextra["proxy_realm"],
                "authid": details.authextra["proxy_authid"],
                "role": details.authextra["proxy_authrole"],
                # the authextra intended for the principal is forwarded from the proxy
                "extra": details.authextra.get("proxy_authextra", None),
            }
            self._assign_principal(principal)

            self.log.debug(
                "{klass}.hello(realm={realm}, details={details}) -> principal={principal}",
                klass=self.__class__.__name__,
                realm=realm,
                details=details,
                principal=principal,
            )
            return self._accept()

        def error(_err):
            return Deny("Internal error: {}".format(_err))

        txaio.add_callbacks(f, assign, error)
        return f


IPendingAuth.register(PendingAuthCryptosign)


class PendingAuthCryptosign2(PendingAuthCryptosign):
    """
    Pending WAMP-Cryptosign2 authentication (authmethod ``cryptosign2``).

    cryptosign2 replaces the legacy ``cryptosign`` construction and fixes its three
    structural flaws (GHSA-c6c2-36h5-gwm3 / wamp-proto#585): the malleable
    ``challenge XOR channel_id`` binding, the node-key signing oracle, and the
    missing domain separation. Both parties Ed25519-sign a domain-separated
    SHA-256 hash of a co-determined, length-prefixed transcript ``T`` (see
    :func:`autobahn.wamp.cryptosign.cryptosign2_build_transcript`).

    The router proof is **oracle-free**: the node key signs the *router*-labeled
    transcript it co-determines (its own nonce + both pubkeys) via the restricted
    ``crossbar.sign_cryptosign2`` controller procedure - never client-supplied
    bytes, and never via the unrestricted ``crossbar.sign`` used by the legacy
    handler (which is left unchanged this release; see issue #2431 / the §5 gate).

    The ``static``, ``dynamic`` and ``function`` authenticators are all supported:
    the static path resolves the principal from the configured ``principals``
    database, while the dynamic and function paths resolve it via the configured
    authenticator. All three then run the same oracle-free cryptosign2 challenge
    (the dynamic path backs the edge->master management uplink, leg C3 of the
    node-key signing-oracle sweep; crossbar #2455).
    """

    log = txaio.make_logger()

    AUTHMETHOD = "cryptosign2"

    # the client-labeled transcript fields, stored in hello() and verified in
    # authenticate() (set per pending-auth instance)
    _cs2_transcript: Optional[Dict[str, Any]] = None

    def _validate_channel_binding(self, details: HelloDetails):
        """
        Resolve and validate the requested channel binding (shared with legacy
        semantics, #2037): returns ``(requested_channel_binding, deny_or_None)``.
        """
        requested_channel_binding = details.authextra.get("channel_binding", None) if details.authextra else None
        if requested_channel_binding is not None:
            self._channel_id = self._channel_id_map.get(requested_channel_binding, None)
        if requested_channel_binding is not None and requested_channel_binding not in ["tls-unique", "tls-exporter"]:
            return requested_channel_binding, Deny(
                message='invalid channel binding type "{}" requested'.format(requested_channel_binding)
            )
        if requested_channel_binding in ["tls-unique", "tls-exporter"] and not self._channel_id:
            # never authenticate without the channel binding the client requested (fail closed)
            return requested_channel_binding, Deny(
                message='channel binding "{}" requested, but the transport has no TLS channel ID'.format(
                    requested_channel_binding
                )
            )
        if self._config.get("channel_binding", "optional") == "required" and not self._channel_id:
            return requested_channel_binding, Deny(
                message='channel binding is "required" in the WAMP-Cryptosign2 configuration, '
                "but the session is not channel bound"
            )
        return requested_channel_binding, None

    def _validate_pubkey_and_nonce(self, details: HelloDetails):
        """
        Extract the mandatory public key (hex) and 32-byte nonce of the connecting peer
        from ``HELLO.authextra``: returns ``(pubkey, nonce_client, deny_or_None)``.
        """
        # the client's public key `pk_client` (hex), MANDATORY for cryptosign2
        pubkey = details.authextra.get("pubkey", None) if details.authextra else None
        if not pubkey:
            return None, None, Deny(message="cryptosign2 requires 'pubkey' in HELLO.authextra")

        # the client's MANDATORY 32-byte nonce `n_c` (hex) - security-critical (D5)
        nonce_client_hex = details.authextra.get("nonce", None) if details.authextra else None
        if not nonce_client_hex:
            return None, None, Deny(message="cryptosign2 requires a client 'nonce' in HELLO.authextra")
        try:
            nonce_client = binascii.a2b_hex(nonce_client_hex)
        except (binascii.Error, ValueError, TypeError):
            return None, None, Deny(message="invalid 'nonce' in HELLO.authextra - must be hex encoded")
        if len(nonce_client) != 32:
            return None, None, Deny(message="invalid 'nonce' in HELLO.authextra - must be 32 bytes")

        return pubkey, nonce_client, None

    def _make_cryptosign2_challenge(self, pubkey_hex: str, nonce_client: bytes, requested_channel_binding):
        """
        Produce the oracle-free cryptosign2 CHALLENGE for a resolved principal whose
        public key is ``pubkey_hex`` (hex). Shared by the static, dynamic and function
        authenticators. Returns a Deferred firing the :class:`Challenge` (a controller
        round-trip signs the ROUTER proof with the node key).
        """
        self._verify_key = VerifyKey(pubkey_hex, encoder=nacl.encoding.HexEncoder)

        # the router's fresh 32-byte nonce `n_r`
        nonce_router = os.urandom(32)
        pubkey_client = binascii.a2b_hex(pubkey_hex)

        # the transcript fields both parties bind; realm/authid/authrole are left
        # unbound this release (optional slots, zero-length - D-T2 option A)
        transcript = {
            "channel_binding": requested_channel_binding,
            "channel_id": self._channel_id,
            "pubkey_client": pubkey_client,
            "nonce_router": nonce_router,
            "nonce_client": nonce_client,
        }

        controller = self._realm_container.get_controller_session()

        # oracle-free router proof: sign the ROUTER-labeled transcript with the node key
        signature_d = controller.call("crossbar.sign_cryptosign2", transcript)
        pubkey_d = controller.call("crossbar.get_public_key")

        extra: Dict[str, Any] = {
            "nonce": binascii.b2a_hex(nonce_router).decode(),
            "channel_binding": requested_channel_binding,
        }

        def _on_sign_ok(signature):
            extra["signature"] = binascii.b2a_hex(signature).decode()

        def _on_pubkey_ok(pubkey_router_hex):
            extra["pubkey"] = pubkey_router_hex
            # the client transcript we will verify in authenticate() binds the same
            # router pubkey the client is handed in CHALLENGE
            self._cs2_transcript = dict(
                transcript,
                pubkey_router=binascii.a2b_hex(pubkey_router_hex),
                authmethod="cryptosign2",
            )

        signature_d.addCallback(_on_sign_ok)
        pubkey_d.addCallback(_on_pubkey_ok)

        d = txaio.gather([signature_d, pubkey_d])
        d.addCallback(lambda _: Challenge(self._authmethod, extra))
        return d

    def hello(self, realm: str, details: HelloDetails) -> Union[Accept, Deny, Challenge]:
        self.log.info(
            '{func}::hello(realm="{realm}", authid="{authid}", authrole="{authrole}")',
            func=hltype(self.hello),
            realm=hlid(realm),
            authid=hlid(details.authid),
            authrole=hlid(details.authrole),
        )

        requested_channel_binding, deny = self._validate_channel_binding(details)
        if deny:
            return deny

        pubkey, nonce_client, deny = self._validate_pubkey_and_nonce(details)
        if deny:
            return deny

        # remember the realm/authid the client requested to join (if any)
        self._realm = realm
        self._authid = details.authid

        if self._config["type"] == "static":
            self._authprovider = "static"

            # resolve the principal from the static principals database (reusing the
            # pubkey->authid map built in __init__); mirrors the legacy static path
            if self._pubkey_to_authid is None:
                return Deny(message="cryptosign2 static authenticator requires 'principals' configuration")
            if self._authid is None:
                self._authid = self._pubkey_to_authid.get(pubkey, None)
                if self._authid is None:
                    return Deny(message="cannot identify client: no authid requested and no principal for pubkey")
            principals = self._config.get("principals", {})
            if self._authid not in principals:
                return Deny(message='no principal with authid "{}" exists'.format(self._authid))
            principal = principals[self._authid]
            if pubkey not in principal["authorized_keys"]:
                return Deny(message="extra.pubkey provided does not match any authorized_keys for the principal")

            error = self._assign_principal(principal)
            if error:
                return error

            return self._make_cryptosign2_challenge(pubkey, nonce_client, requested_channel_binding)

        elif self._config["type"] == "dynamic":
            self._authprovider = "dynamic"

            d = Deferred()

            d1 = txaio.as_future(self._init_dynamic_authenticator)

            def initialized(error=None):
                if error:
                    d.errback(error)
                    return

                self._session_details["authmethod"] = self._authmethod  # from AUTHMETHOD, via base
                self._session_details["authid"] = details.authid
                self._session_details["authrole"] = details.authrole
                self._session_details["authextra"] = details.authextra

                assert self._authenticator_session is not None
                d2 = self._authenticator_session.call(
                    self._authenticator, realm, details.authid, self._session_details
                )

                def on_authenticate_ok(principal):
                    _error = self._assign_principal(principal)
                    if _error:
                        d.callback(_error)
                        return

                    # SECURITY: the key the router challenges and later verifies MUST be the
                    # public key the client proves possession of in HELLO. The dynamic
                    # authenticator resolves identity (realm/authid/authrole), but must not be
                    # able to swap in a different key - bind its returned pubkey to the HELLO
                    # pubkey and fail closed on any mismatch.
                    principal_pubkey = principal.get("pubkey", pubkey)
                    if principal_pubkey != pubkey:
                        d.callback(Deny(message="cryptosign2: principal pubkey does not match the HELLO pubkey"))
                        return

                    chal_d = self._make_cryptosign2_challenge(pubkey, nonce_client, requested_channel_binding)
                    chal_d.addCallbacks(d.callback, d.errback)

                def on_authenticate_error(_error):
                    try:
                        d.callback(self._marshal_dynamic_authenticator_error(_error))
                    except:
                        self.log.failure()
                        d.callback(_error)

                d2.addCallbacks(on_authenticate_ok, on_authenticate_error)
                return d2

            def initialized_error(fail):
                self.log.failure("Internal error (3): {log_failure.value}", failure=fail)
                d.errback(fail)

            d1.addCallbacks(initialized, initialized_error)

            return d

        elif self._config["type"] == "function":
            self._authprovider = "function"

            init_d = txaio.as_future(self._init_function_authenticator)

            def init(_error):
                if _error:
                    return _error

                self._session_details["authmethod"] = self._authmethod  # from AUTHMETHOD, via base
                self._session_details["authid"] = details.authid
                self._session_details["authrole"] = details.authrole
                self._session_details["authextra"] = details.authextra

                auth_d = txaio.as_future(self._authenticator, realm, details.authid, self._session_details)

                def on_authenticate_ok(principal):
                    _error = self._assign_principal(principal)
                    if _error:
                        return _error

                    principal_pubkey = principal.get("pubkey", pubkey)
                    if principal_pubkey != pubkey:
                        return Deny(message="cryptosign2: principal pubkey does not match the HELLO pubkey")

                    return self._make_cryptosign2_challenge(pubkey, nonce_client, requested_channel_binding)

                def on_authenticate_error(err):
                    try:
                        return self._marshal_dynamic_authenticator_error(err)
                    except Exception as e:
                        _error = ApplicationError.AUTHENTICATION_FAILED
                        message = "marshalling of function-based authenticator error return failed: {}".format(e)
                        self.log.warn(
                            "{klass}.hello.on_authenticate_error() - {msg}",
                            klass=self.__class__.__name__,
                            msg=message,
                        )
                        return Deny(_error, message)

                auth_d.addCallbacks(on_authenticate_ok, on_authenticate_error)
                return auth_d

            init_d.addBoth(init)
            return init_d

        else:
            # should not arrive here, as config errors should be caught earlier
            return Deny(
                message='invalid authentication configuration (authentication type "{}" is unknown)'.format(
                    self._config["type"]
                )
            )

    def authenticate(self, signature: str) -> Union[Accept, Deny]:
        """
        Verify the client's 64-byte detached cryptosign2 signature (hex) over the
        SHA-256 of the client-labeled transcript. cryptosign2 transmits the
        detached signature only (no legacy signature||message echo).
        """
        try:
            if not isinstance(signature, str):
                return Deny(message="invalid type {} for signed message".format(type(signature)))
            try:
                sig = binascii.a2b_hex(signature)
            except (binascii.Error, ValueError, TypeError):
                return Deny(message="signed message is invalid (not a HEX encoded string)")
            if len(sig) != 64:
                return Deny(message="cryptosign2 signature has invalid length (was {}, expected 64)".format(len(sig)))

            assert self._verify_key is not None
            assert self._cs2_transcript is not None
            if not cryptosign2_verify(self._verify_key, sig, CRYPTOSIGN2_LABEL_CLIENT, **self._cs2_transcript):
                return Deny(message="cryptosign2 signature verification failed")

            return self._on_verified()

        except Exception as e:
            self.log.failure()
            return Deny(message="INTERNAL ERROR ({})".format(e))

    def _on_verified(self) -> Union[Accept, Deny]:
        """
        Called once the peer has proven possession of its private key.
        """
        return self._accept()


IPendingAuth.register(PendingAuthCryptosign2)


class PendingAuthCryptosign2Proxy(PendingAuthCryptosign2):
    """
    Pending WAMP-Cryptosign2 authentication with additions for proxy
    (authmethod ``cryptosign2-proxy``).

    The peer is a *proxy node*, which has already authenticated the actual client and
    forwards the client's identity in the ``proxy_*`` fields of ``HELLO.authextra``. This
    identity can only be trusted if the peer is an authorized proxy, so the proxy node
    itself is authenticated first: its public key must be listed in ``principals``, and it
    must prove possession of the private key in the regular cryptosign2 handshake. Only then
    is the forwarded identity applied to the session (crossbar #2465).
    """

    log = txaio.make_logger()
    AUTHMETHOD = "cryptosign2-proxy"

    # the client identity forwarded by the proxy: unverified until _on_verified()
    _forwarded_principal: Optional[Dict[str, Any]] = None

    def hello(self, realm: str, details: HelloDetails) -> Union[Accept, Deny, Challenge]:
        if not details.authextra:
            return Deny(message="missing required details.authextra")
        for attr in ["proxy_authid", "proxy_authrole", "proxy_realm"]:
            if attr not in details.authextra:
                return Deny(message="missing required attribute {} in details.authextra".format(attr))

        requested_channel_binding, deny = self._validate_channel_binding(details)
        if deny:
            return deny

        pubkey, nonce_client, deny = self._validate_pubkey_and_nonce(details)
        if deny:
            return deny

        # a proxy node is identified by its public key only: the authid it announces (its
        # node ID) and the realm and role of the principal have no effect
        if self._config["type"] != "static" or self._pubkey_to_authid is None:
            return Deny(message="cryptosign2-proxy requires a static configuration with 'principals'")
        if pubkey not in self._pubkey_to_authid:
            self.log.warn(
                "{func} proxy connection denied: public key {pubkey} is not listed in principals",
                func=hltype(self.hello),
                pubkey=hlval(pubkey),
            )
            return Deny(message="extra.pubkey provided does not match any authorized_keys of the principals")
        self._authprovider = "static"

        self._forwarded_principal = {
            "realm": details.authextra["proxy_realm"],
            "authid": details.authextra["proxy_authid"],
            "role": details.authextra["proxy_authrole"],
            "extra": details.authextra.get("proxy_authextra", None),
        }

        return self._make_cryptosign2_challenge(pubkey, nonce_client, requested_channel_binding)

    def _on_verified(self) -> Union[Accept, Deny]:
        # the peer is an authorized proxy node: now apply the client identity it forwards
        error = self._assign_principal(self._forwarded_principal)
        if error:
            return error
        return self._accept()


IPendingAuth.register(PendingAuthCryptosign2Proxy)
