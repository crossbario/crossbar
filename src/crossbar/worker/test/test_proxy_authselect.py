#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""
Proxy->backend authmethod selection (crossbar #2458, leg C4 of the node-key signing-oracle
sweep). The proxy prefers the oracle-free WAMP-Cryptosign2 proxy authmethod
(cryptosign2-proxy) over the legacy cryptosign-proxy, which is kept only as a negotiated
fallback for a pre-#2458 backend (mixed-version cluster), then anonymous-proxy.
"""

import unittest

from crossbar.worker.proxy import _select_proxy_authmethod


class SelectProxyAuthmethodTests(unittest.TestCase):
    def test_prefers_cryptosign2_over_legacy(self):
        # when the backend offers both, cryptosign2-proxy (oracle-free) wins
        cfg = {"auth": {"cryptosign2-proxy": {}, "cryptosign-proxy": {}}}
        self.assertEqual(_select_proxy_authmethod(cfg), "cryptosign2-proxy")

    def test_cryptosign2_only(self):
        self.assertEqual(_select_proxy_authmethod({"auth": {"cryptosign2-proxy": {}}}), "cryptosign2-proxy")

    def test_legacy_cryptosign_fallback(self):
        # a pre-#2458 backend offering only legacy cryptosign-proxy is still usable
        self.assertEqual(_select_proxy_authmethod({"auth": {"cryptosign-proxy": {}}}), "cryptosign-proxy")

    def test_prefers_cryptosign_over_anonymous(self):
        cfg = {"auth": {"cryptosign-proxy": {}, "anonymous-proxy": {}}}
        self.assertEqual(_select_proxy_authmethod(cfg), "cryptosign-proxy")

    def test_anonymous_proxy(self):
        self.assertEqual(_select_proxy_authmethod({"auth": {"anonymous-proxy": {}}}), "anonymous-proxy")

    def test_no_auth_key_defaults_to_anonymous(self):
        # no "auth" configured at all -> anonymous-proxy (callers still enforce UDS-only)
        self.assertEqual(_select_proxy_authmethod({}), "anonymous-proxy")

    def test_empty_auth_defaults_to_anonymous(self):
        self.assertEqual(_select_proxy_authmethod({"auth": {}}), "anonymous-proxy")

    def test_unknown_only_returns_none(self):
        # an auth block offering only methods this node cannot use for a proxy connection
        self.assertIsNone(_select_proxy_authmethod({"auth": {"wampcra": {}}}))


if __name__ == "__main__":
    unittest.main()
