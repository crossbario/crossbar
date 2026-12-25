#####################################################################################
#
#  Copyright (c) typedef int GmbH
#  SPDX-License-Identifier: EUPL-1.2
#
#####################################################################################
"""Verify the community/standalone router path is NumPy- and cfxdb-free
(crossbario/crossbar#2429).

NumPy and cfxdb ship with the optional ``crossbar[db]`` extra (cfxdb requires
NumPy, which has no PyPy 3.12 wheel). The community router -- routing, auth,
WebSocket, and the memory/file cookie stores -- must import and run without
them, so a base ``pip install crossbar`` works on PyPy 3.12. Configuring the
database-backed cookie store without the extra must fail with a clear,
actionable error, not a bare ImportError or a silent fallback.

The check runs in a child interpreter where NumPy and cfxdb are made un-findable
(by wrapping ``importlib.machinery.PathFinder.find_spec``), so it is meaningful
even though the test environment itself has them installed.
"""

import json
import os
import subprocess
import sys
import textwrap


def test_community_router_without_numpy_and_cfxdb():
    code = textwrap.dedent(
        """
        import importlib.machinery as _machinery

        # Make NumPy and cfxdb un-findable, as if `crossbar[db]` were not installed.
        _orig_find_spec = _machinery.PathFinder.find_spec

        def _no_db(name, path=None, target=None):
            if name.split(".")[0] in ("numpy", "cfxdb"):
                return None
            return _orig_find_spec(name, path, target)

        _machinery.PathFinder.find_spec = _no_db

        import sys

        # The community router import path must not pull NumPy or cfxdb.
        import crossbar.interfaces            # noqa: F401  (pulls xbr._schema -> zlmdb, both NumPy-free)
        import crossbar.router.cookiestore as cs
        import crossbar.router.protocol       # noqa: F401  (imports the cookie-store classes)

        assert "numpy" not in sys.modules, "community path must not import numpy"
        assert "cfxdb" not in sys.modules, "community path must not import cfxdb"

        # Memory- and file-backed cookie stores work without NumPy/cfxdb.
        mem = cs.CookieStoreMemoryBacked({"store": {"type": "memory"}, "name": "cbtid"})
        cbtid, header = mem.create()
        assert cbtid and header

        # The database-backed cookie store fails loud (actionable message), not a
        # bare ImportError and not a silent fallback.
        try:
            cs.CookieStoreDatabaseBacked("/tmp/_xbr_cb_2429", {"store": {"type": "database", "path": ".cookies"}})
        except RuntimeError as e:
            assert "crossbar[db]" in str(e), str(e)
        else:
            raise AssertionError("expected RuntimeError for the database cookie store without crossbar[db]")

        print("OK-COMMUNITY-NO-DB")
        """
    )
    res = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, "child failed:\n" + res.stdout + res.stderr
    assert "OK-COMMUNITY-NO-DB" in res.stdout, res.stdout


def _run_without_db(tmp_path, *args, until=None):
    """
    Run the crossbar command where NumPy and cfxdb can not be imported, also not by the workers.
    Returns the exit code and output. Terminates the command when the output has the text ``until``.
    """
    (tmp_path / "sitecustomize.py").write_text(
        textwrap.dedent(
            """
            import importlib.machinery as _machinery

            _orig_find_spec = _machinery.PathFinder.find_spec

            def _no_db(name, path=None, target=None):
                if name.split(".")[0] in ("numpy", "cfxdb"):
                    return None
                return _orig_find_spec(name, path, target)

            _machinery.PathFinder.find_spec = _no_db
            """
        )
    )
    env = dict(os.environ, PYTHONUNBUFFERED="1")
    env["PYTHONPATH"] = os.pathsep.join([str(tmp_path)] + [p for p in [env.get("PYTHONPATH")] if p])
    code = "import sys, crossbar; sys.argv[0] = 'crossbar'; crossbar.run()"
    process = subprocess.Popen(
        [sys.executable, "-c", code, *args], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    output = ""
    for line in process.stdout:
        output += line
        if until and until in line:
            process.terminate()
            break
    output += process.communicate(timeout=30)[0]
    return process.returncode, output


def test_version_and_legal_without_numpy_and_cfxdb(tmp_path):
    for command, text in [("version", "Release key"), ("legal", "LICENSE")]:
        code, output = _run_without_db(tmp_path, command)
        assert code == 0, output
        assert text in output, output


def test_start_node_without_numpy_and_cfxdb(tmp_path):
    """
    A node with a router worker starts.
    """
    transport = {"type": "rawsocket", "endpoint": {"type": "unix", "path": "router.sock"}}
    realm = {"name": "realm1", "roles": [{"name": "anonymous"}]}
    config = {"version": 2, "workers": [{"type": "router", "realms": [realm], "transports": [transport]}]}
    cbdir = tmp_path / "node"
    cbdir.mkdir()
    (cbdir / "config.json").write_text(json.dumps(config))
    # a node which can not start exits
    _, output = _run_without_db(tmp_path, "start", "--cbdir", str(cbdir), until="NODE_BOOT_COMPLETE")
    assert "NODE_BOOT_COMPLETE" in output, output
