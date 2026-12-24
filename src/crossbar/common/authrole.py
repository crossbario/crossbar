#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
WAMP authroles with a fixed name and meaning in Crossbar.io.
"""

__all__ = ("AUTHROLE_RLINK", "AUTHMETHODS_RLINK", "is_rlink_session")

#: The authrole of the sessions of router-to-router links (rlinks) connected from other
#: router nodes. Always refer to this constant, do not repeat the name.
AUTHROLE_RLINK = "rlink"

#: The authentication methods that can assign :data:`AUTHROLE_RLINK`: the other router node
#: must prove possession of its key on the connection of the link itself. Legacy
#: ``cryptosign`` is for migration only, and needs ``--insecure-legacy``.
AUTHMETHODS_RLINK = ("cryptosign2", "cryptosign")


def is_rlink_session(session) -> bool:
    """
    Check if the session belongs to a router-to-router link: either the local leg of a link of
    this router (which is embedded), or a link connected from another router node.

    :param session: A session attached to this router.
    """
    if getattr(session, "IS_LOCAL_RLINK_LEG", None) is True:
        return True
    return session._authrole == AUTHROLE_RLINK and session._authmethod in AUTHMETHODS_RLINK
