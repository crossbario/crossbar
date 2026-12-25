#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
WAMP authroles with a fixed name and meaning in Crossbar.io.
"""

from autobahn.wamp.exception import ApplicationError

__all__ = (
    "AUTHROLE_TRUSTED",
    "AUTHROLE_RLINK",
    "AUTHMETHODS_RLINK",
    "TRUSTED_DENIED",
    "check_embedded_authrole",
    "is_rlink_session",
)

#: The authrole of the sessions of Crossbar.io itself which are embedded in a router, e.g. the service
#: agent of a realm. They may do anything. No session of a client or of user code can get this
#: authrole: not by authentication, and not when embedded in a worker (#2370). Always refer to
#: this constant, do not repeat the name.
AUTHROLE_TRUSTED = "trusted"

#: The authrole of the sessions of router-to-router links (rlinks) connected from other
#: router nodes. Always refer to this constant, do not repeat the name.
AUTHROLE_RLINK = "rlink"

#: The authentication methods that can assign :data:`AUTHROLE_RLINK`: the other router node
#: must prove possession of its key on the connection of the link itself. Legacy
#: ``cryptosign`` is for migration only, and needs ``--insecure-legacy``.
AUTHMETHODS_RLINK = ("cryptosign2", "cryptosign")


#: Why a session with :data:`AUTHROLE_TRUSTED` is refused.
TRUSTED_DENIED = 'the role "{}" is reserved for sessions of Crossbar.io itself'.format(AUTHROLE_TRUSTED)


def check_embedded_authrole(authrole: str):
    """
    Check the authrole configured for a session which is added to a router without
    authentication, for user code or on behalf of clients (#2370).

    :param authrole: The configured authrole.
    """
    if authrole == AUTHROLE_TRUSTED:
        raise ApplicationError("crossbar.error.invalid_configuration", TRUSTED_DENIED)


def is_rlink_session(session) -> bool:
    """
    Check if the session belongs to a router-to-router link: either the local leg of a link of
    this router (which is embedded), or a link connected from another router node.

    :param session: A session attached to this router.
    """
    if getattr(session, "IS_LOCAL_RLINK_LEG", None) is True:
        return True
    return session._authrole == AUTHROLE_RLINK and session._authmethod in AUTHMETHODS_RLINK
