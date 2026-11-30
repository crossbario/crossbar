#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################

import os
import re

from twisted.trial import unittest

import crossbar


class NetworkWebDebugTests(unittest.TestCase):
    """
    Guard against shipping the XBR Network onboarding web app (``crossbar.network._web``)
    with Flask's debug mode enabled by default (GHSA-wg77-wwvp-h2pp, CWE-489 "active debug
    code").

    The app is only ever served through a plain WSGI container (Twisted ``WSGIResource``),
    so it never mounts the Werkzeug interactive debugger console (that middleware is added
    only by ``app.run(debug=True)`` / ``run_simple(use_debugger=True)``, neither of which
    this module uses) - but a hardcoded ``DEBUG = True`` is still unsafe default hygiene and
    must not ship. The module's ``__main__`` keeps an explicit ``--debug`` opt-in flag which
    defaults to off.
    """

    def _web_source(self):
        # Read the source WITHOUT importing crossbar.network: the network personality's
        # optional dependencies (e.g. "cid") are not installed in the default/router
        # install, so importing crossbar.network._web raises ModuleNotFoundError.
        web_py = os.path.join(os.path.dirname(crossbar.__file__), "network", "_web.py")
        with open(web_py, "r", encoding="utf8") as f:
            return f.read()

    def test_debug_not_hardcoded_on(self):
        """The module must not hardcode ``app.config["DEBUG"] = True``."""
        src = self._web_source()
        hardcoded_on = re.compile(r"""app\.config\[\s*['"]DEBUG['"]\s*\]\s*=\s*True""")
        self.assertIsNone(
            hardcoded_on.search(src),
            "crossbar.network._web must not hardcode Flask DEBUG=True (GHSA-wg77-wwvp-h2pp)",
        )

    def test_debug_secure_default(self):
        """The module must set a secure default of ``app.config["DEBUG"] = False``."""
        src = self._web_source()
        secure_default = re.compile(r"""app\.config\[\s*['"]DEBUG['"]\s*\]\s*=\s*False""")
        self.assertIsNotNone(
            secure_default.search(src),
            "crossbar.network._web must set a secure default Flask DEBUG=False (GHSA-wg77-wwvp-h2pp)",
        )
