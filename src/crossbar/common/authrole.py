#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
WAMP authroles with a fixed name and meaning in Crossbar.io.
"""

__all__ = ("AUTHROLE_RLINK", "AUTHMETHODS_RLINK")

#: The authrole of the sessions of router-to-router links (rlinks) connected from other
#: router nodes. Always refer to this constant, do not repeat the name.
AUTHROLE_RLINK = "rlink"

#: The authentication methods that can assign :data:`AUTHROLE_RLINK`: the other router node
#: must prove possession of its key on the connection of the link itself. Legacy
#: ``cryptosign`` is for migration only, and needs ``--insecure-legacy``.
AUTHMETHODS_RLINK = ("cryptosign2", "cryptosign")
