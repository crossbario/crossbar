#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
WAMP error URIs which Autobahn does not define.
"""

__all__ = ("ERROR_NETWORK_FAILURE", "LINK_LOST_DURING_CALL")

#: "A Router encountered a network failure" (WAMP Advanced Profile): the router-to-router link
#: to the router of the callee was lost during a call. This is not ``wamp.error.canceled``, which
#: the caller also gets when it cancels the call itself, or when an ordinary callee leaves.
ERROR_NETWORK_FAILURE = "wamp.error.network_failure"

#: The error message for a call which failed with :data:`ERROR_NETWORK_FAILURE`.
LINK_LOST_DURING_CALL = "router-to-router link lost during the call: the procedure may or may not have been executed"
