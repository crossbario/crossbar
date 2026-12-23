###############################################################################
#
# Crossbar.io Shell
# Copyright (c) typedef int GmbH. Licensed under EUPLv1.2.
#
###############################################################################

import argparse
import binascii
import os
import sys

import txaio
from autobahn.twisted.wamp import ApplicationRunner, ApplicationSession
from autobahn.wamp import cryptosign
from autobahn.wamp.exception import ApplicationError
from autobahn.websocket.util import parse_url

__all__ = ("ShellClient", "ManagementClientSession", "run", "create_management_session")

from twisted.internet.defer import Deferred

from crossbar.shell.command import CmdListManagementRealms


class _Cryptosign2ClientMixin:
    """
    WAMP-Cryptosign2 connecting-side helper for the shell's management client sessions.

    The shell authenticates to Crossbar.io Master with the operator's key. The master's
    management listener authenticates with **WAMP-Cryptosign2** by default (crossbar
    #2455), which removes the node-key signing oracle on that listener
    (GHSA-c6c2-36h5-gwm3 / wamp-proto#585). cryptosign2 is mutual: this client verifies
    the master's proof over the ROUTER-labeled transcript and returns its own 64-byte
    detached CLIENT proof, signed in-process with the operator key. Legacy "cryptosign"
    remains selectable (``extra["authmethod"] = "cryptosign"``) for a pre-#2455 master.
    """

    def _cs2_resolve_channel_binding(self):
        # select the TLS channel binding by negotiated TLS version: "tls-exporter" (RFC 9266)
        # on TLS 1.3, "tls-unique" (RFC 5929) on TLS <= 1.2, none without a TLS channel ID (#2037)
        channel_id_map = self.transport.transport_details.channel_id or {}
        return (
            "tls-exporter"
            if "tls-exporter" in channel_id_map
            else "tls-unique"
            if "tls-unique" in channel_id_map
            else None
        )

    def _cs2_authextra(self):
        """
        Build HELLO.authextra for the configured management-uplink authmethod (default
        ``cryptosign2``). Sets ``self._channel_binding``, ``self._mgmt_authmethod``,
        ``self._pubkey`` and ``self._nonce_client`` for use in onChallenge.
        """
        assert self.config.extra is not None
        self._channel_binding = self._cs2_resolve_channel_binding()
        self._mgmt_authmethod = self.config.extra.get("authmethod_cryptosign") or "cryptosign2"
        self._pubkey = binascii.a2b_hex(self._key.public_key())

        extra = {
            # forward the client pubkey: this lets the router identify us by key
            "pubkey": self._key.public_key(),
            "channel_binding": self._channel_binding,
        }
        if self._mgmt_authmethod == "cryptosign2":
            # the MANDATORY 32-byte client nonce (cryptosign2 D5, security-critical)
            self._nonce_client = os.urandom(32)
            extra["nonce"] = binascii.b2a_hex(self._nonce_client).decode()
        else:
            # legacy cryptosign (migration opt-in): historical placeholders
            self._nonce_client = None
            extra["trustroot"] = self.config.extra.get("trustroot", None)
            extra["challenge"] = self.config.extra.get("challenge", None)

        # used for user login/registration activation code
        for k in ["activation_code", "request_new_activation_code"]:
            if k in self.config.extra and self.config.extra[k]:
                extra[k] = self.config.extra[k]
        return extra

    def _cs2_onchallenge(self, challenge):
        """Verify the master proof (cryptosign2) and return the client proof, or sign the legacy challenge."""
        # downgrade guard: never sign a method other than the one we requested
        if challenge.method != self._mgmt_authmethod:
            raise Exception(
                "internal error: we asked to authenticate using {!r}, but now received a challenge for {}".format(
                    self._mgmt_authmethod, challenge.method
                )
            )

        channel_id_type = self._channel_binding
        channel_id_map = self.transport.transport_details.channel_id or {}
        channel_id = channel_id_map.get(channel_id_type, None) if channel_id_type else None

        if challenge.method == "cryptosign2":
            from autobahn.wamp.cryptosign import (
                CRYPTOSIGN2_LABEL_CLIENT,
                CRYPTOSIGN2_LABEL_ROUTER,
                CryptosignKey,
                cryptosign2_digest,
            )

            extra = challenge.extra or {}
            for k in ("nonce", "pubkey", "signature"):
                if k not in extra:
                    raise Exception("cryptosign2 CHALLENGE is missing '{}'".format(k))
            nonce_router = binascii.a2b_hex(extra["nonce"])
            pubkey_router = binascii.a2b_hex(extra["pubkey"])
            sig_router = binascii.a2b_hex(extra["signature"])

            # anchor the master key against a configured trustroot pin (if any)
            trustroot = self.config.extra.get("trustroot", None)
            if trustroot is not None and extra["pubkey"] != trustroot:
                raise Exception("cryptosign2 master pubkey does not match the configured trustroot")

            # the channel-binding TYPE is bound in the transcript and must agree
            confirmed = extra.get("channel_binding", None)
            cb_type = self._channel_binding or None
            if cb_type != (confirmed or None):
                raise Exception(
                    "cryptosign2 channel-binding type mismatch (client {!r} vs router {!r})".format(cb_type, confirmed)
                )
            if cb_type and channel_id is None:
                raise Exception(
                    "cryptosign2 channel binding {!r} requested but the transport provides no matching "
                    "channel id".format(cb_type)
                )

            transcript = dict(
                channel_binding=cb_type,
                channel_id=channel_id,
                pubkey_router=pubkey_router,
                nonce_router=nonce_router,
                nonce_client=self._nonce_client,
            )

            # verify the master's ROUTER proof, ABORT on failure
            router_key = CryptosignKey.from_pubkey(pubkey_router)
            if not router_key.verify_cryptosign2(
                sig_router,
                CRYPTOSIGN2_LABEL_ROUTER,
                pubkey_client=self._pubkey,
                authmethod="cryptosign2",
                **transcript,
            ):
                raise Exception("cryptosign2 master proof verification failed")

            # sign the CLIENT proof in-process with the operator key (CLIENT label and our
            # own pubkey_client forced; never caller-chosen bytes)
            fields = dict(transcript, pubkey_client=self._pubkey, authmethod="cryptosign2")
            digest = cryptosign2_digest(CRYPTOSIGN2_LABEL_CLIENT, **fields)
            signed = self._key.sign(digest)
            signed.addCallback(lambda sig: binascii.b2a_hex(sig).decode())
            return signed

        # legacy cryptosign (migration opt-in)
        return self._key.sign_challenge(challenge, channel_id=channel_id, channel_id_type=channel_id_type)


class ShellClient(_Cryptosign2ClientMixin, ApplicationSession):
    """
    Management CLI application session.
    """

    def onConnect(self):  # noqa: N802
        self.log.info("{klass}.onConnect()", klass=self.__class__.__name__)

        self._key = self.config.extra["key"]
        assert self.config.extra is not None
        self._command = self.config.extra.get("command", None)
        self._main = self.config.extra.get("main", None)

        extra = self._cs2_authextra()

        # now request to join ..
        self.join(
            self.config.realm,
            authmethods=[self._mgmt_authmethod],
            authid=self.config.extra.get("authid", None),
            authrole=self.config.extra.get("authrole", None),
            authextra=extra,
        )

    def onChallenge(self, challenge):  # noqa: N802
        self.log.info("{klass}.onChallenge(challenge={challenge})", klass=self.__class__.__name__, challenge=challenge)

        try:
            sig = self._cs2_onchallenge(challenge)
        except Exception as e:
            self.log.failure()
            self.leave(ApplicationError.AUTHENTICATION_FAILED, str(e))
        else:
            return sig

    async def onJoin(self, details):  # noqa: N802
        self.log.info("{klass}.onJoin(details={details})", klass=self.__class__.__name__, details=details)

        assert self.config.extra is not None
        done = self.config.extra.get("done", None)

        result = None
        error = None
        if self._command:
            self.log.info("{klass}: running command {command}", klass=self.__class__.__name__, command=self._command)
            try:
                result = await self._command.run(self)
                self.log.info("command run with result {result}", result=result)
            except Exception as e:
                self.log.warn("command failed: {error}", error=e)
                error = e
        elif self._main:
            self.log.info("{klass}: running main function {main}", klass=self.__class__.__name__, main=self._main)
            try:
                result = await self._main(self)
                self.log.info("main run with result {result}", result=result)
            except Exception as e:
                self.log.warn("main failed: {error}", error=e)
                error = e
        else:
            self.log.info("{klass}: no command or main function to run!", klass=self.__class__.__name__)

        if done and not txaio.is_called(done):
            if error:
                self.log.warn(
                    "{klass}: command returned with error ({error})", klass=self.__class__.__name__, error=error
                )
                txaio.reject(done, error)
            else:
                self.log.info(
                    "{klass}: command returned with success ({result})", klass=self.__class__.__name__, result=result
                )
                txaio.resolve(done, (details, result))

        self.log.info("{klass}.onJoin(): finished!", klass=self.__class__.__name__)

        if self._main:
            self.leave()

    def onLeave(self, details):  # noqa: N802
        self.log.info("{klass}.onLeave(details={details})", klass=self.__class__.__name__, details=details)

        # reason=<wamp.error.authentication_failed>
        if details.reason != "wamp.close.normal":
            assert self.config.extra is not None
            done = self.config.extra.get("done", None)
            error = ApplicationError(details.reason, details.message)
            if done and not txaio.is_called(done):
                self.log.warn(
                    "{klass}: command returned with error ({error})", klass=self.__class__.__name__, error=error
                )
                txaio.reject(done, error)

        self.disconnect()

    def onDisconnect(self):  # noqa: N802
        self.log.info("{klass}.onDisconnect()", klass=self.__class__.__name__)
        if self._main:
            try:
                assert self.config.runner is not None
                self.config.runner.stop()
                self.disconnect()
            except:
                self.log.failure()
            from twisted.internet import reactor

            if reactor.running:
                reactor.stop()


class ManagementClientSession(_Cryptosign2ClientMixin, ApplicationSession):
    def onConnect(self):
        self._key = self.config.extra["key"]
        assert self.config.extra is not None

        extra = self._cs2_authextra()

        self.join(
            self.config.realm,
            authmethods=[self._mgmt_authmethod],
            authid=self.config.extra.get("authid", None),
            authrole=self.config.extra.get("authrole", None),
            authextra=extra,
        )

    def onChallenge(self, challenge):
        return self._cs2_onchallenge(challenge)

    def onJoin(self, details):
        if "ready" in self.config.extra:
            self.config.extra["ready"].callback((self, details))

    def onLeave(self, reason):
        self.disconnect()


def create_management_session(
    url="wss://master.xbr.network/ws", realm="com.crossbario.fabric", privkey_file="default.priv"
):
    txaio.start_logging(level="info")

    privkey_file = os.path.join(os.path.expanduser("~/.crossbar"), privkey_file)

    # for authenticating the management client, we need a Ed25519 public/private key pair
    # here, we are reusing the user key - so this needs to exist before
    privkey_hex = None
    user_id = None

    if not os.path.exists(privkey_file):
        raise Exception("private key file {} does not exist".format(privkey_file))
    else:
        with open(privkey_file, "r") as f:
            data = f.read()
            for line in data.splitlines():
                if line.startswith("private-key-ed25519"):
                    privkey_hex = line.split(":")[1].strip()
                if line.startswith("user-id"):
                    user_id = line.split(":")[1].strip()

    if privkey_hex is None:
        raise Exception("no private key found in keyfile!")

    if user_id is None:
        raise Exception("no user ID found in keyfile!")

    url_is_secure, _, _, _, _, _ = parse_url(url)

    key = cryptosign.CryptosignKey.from_bytes(binascii.a2b_hex(privkey_hex))
    extra = {
        "key": key,
        "authid": user_id,
        "ready": Deferred(),
        "return_code": None,
        "command": CmdListManagementRealms(),
        # WAMP-cryptosign TLS channel binding
        "channel_binding": "tls-unique" if url_is_secure else None,
    }

    runner = ApplicationRunner(url=url, realm=realm, extra=extra)
    runner.run(ManagementClientSession, start_reactor=False)

    return extra["ready"]


def run(main=None, parser=None):
    # parse command line arguments
    parser = parser or argparse.ArgumentParser()

    parser.add_argument(
        "--debug", dest="debug", action="store_true", default=False, help='Enable logging at level "debug".'
    )
    parser.add_argument(
        "--url",
        dest="url",
        type=str,
        default="wss://master.xbr.network/ws",
        help="Management service of the XBR Network(default: wss://master.xbr.network/ws",
    )
    parser.add_argument(
        "--realm", dest="realm", type=str, default=None, help="The (management) realm to join on the management server"
    )
    parser.add_argument(
        "--keyfile",
        dest="keyfile",
        type=str,
        default=None,
        help="The private client key file to use for authentication.",
    )
    parser.add_argument(
        "--authmethod",
        dest="authmethod",
        type=str,
        default="cryptosign",
        help="Authentication method: cryptosign or anonymous",
    )

    args = parser.parse_args()

    if args.debug:
        txaio.start_logging(level="debug")
    else:
        txaio.start_logging(level="info")

    args.keyfile = os.path.abspath(os.path.expanduser(args.keyfile))
    print("usering keyfile from", args.keyfile)

    extra = None
    if args.authmethod == "cryptosign":
        # for authenticating the management client, we need a Ed25519 public/private key pair
        # here, we are reusing the user key - so this needs to exist before
        privkey_file = os.path.expanduser(args.keyfile)
        privkey_hex = None
        user_id = None

        if not os.path.exists(privkey_file):
            raise Exception("private key file {} does not exist".format(privkey_file))
        else:
            with open(privkey_file, "r") as f:
                data = f.read()
                for line in data.splitlines():
                    if line.startswith("private-key-ed25519"):
                        privkey_hex = line.split(":")[1].strip()
                    if line.startswith("user-id"):
                        user_id = line.split(":")[1].strip()

        if privkey_hex is None:
            raise Exception("no private key found in keyfile!")

        if user_id is None:
            raise Exception("no user ID found in keyfile!")

        key = cryptosign.CryptosignKey.from_bytes(binascii.a2b_hex(privkey_hex))

        extra = {"args": args, "key": key, "authid": user_id, "main": main, "return_code": None}

    elif args.authmethod == "anonymous":
        extra = {"args": args, "main": main, "return_code": None}

    else:
        raise Exception("logic error")

    runner = ApplicationRunner(url=args.url, realm=args.realm, extra=extra)

    runner.run(ShellClient)

    return_code = extra["return_code"]
    if isinstance(return_code, int) and return_code != 0:
        sys.exit(return_code)


if __name__ == "__main__":
    run()
