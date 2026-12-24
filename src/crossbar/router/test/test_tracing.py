#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import unittest
from unittest import mock

from autobahn.wamp import message

from crossbar.edge.worker.tracing import FabricRouterTrace


def _session(session_id, authid, authrole):
    session = mock.Mock()
    session._session_id = session_id
    session._authid = authid
    session._authrole = authrole
    session._realm = "realm1"
    return session


def _correlated(msg, is_anchor, is_last):
    msg.correlation_id = "corr1"
    msg.correlation_uri = "com.example.proc"
    msg.correlation_is_anchor = is_anchor
    msg.correlation_is_last = is_last
    return msg


class TraceActionTests(unittest.TestCase):
    def test_responder_identity(self):
        """
        The responder in an action trace has the authid and the authrole of its session.
        """
        trace = FabricRouterTrace(None, "trace1", trace_level="action")
        trace._status = "running"

        caller, callee = _session(1, "alice", "frontend"), _session(2, "bob", "backend")
        trace.maybe_trace_rx_msg(caller, _correlated(message.Call(1, "com.example.proc"), True, False))
        trace.maybe_trace_tx_msg(callee, _correlated(message.Invocation(2, 3), False, False))
        trace.maybe_trace_tx_msg(caller, _correlated(message.Result(1), False, True))

        self.assertEqual(len(trace._current_batch), 1)
        action = trace._current_batch[0].marshal()
        self.assertEqual(action["originator"], 1)
        self.assertTrue(action["success"])
        self.assertEqual(len(action["responders"]), 1)
        responder = action["responders"][0]
        self.assertEqual((responder["session_id"], responder["authid"], responder["authrole"]), (2, "bob", "backend"))


if __name__ == "__main__":
    unittest.main()
