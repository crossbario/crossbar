Issue:    crossbario/crossbar#2444
Title:    Release 26.12.1 (coordinated WAMP fleet release)
URL:      https://github.com/crossbario/crossbar/issues/2444
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-25T11:26:35Z
Comments: 0
Frozen:   2026-12-25T11:27:05Z by `just new-branch`
SHA-256:  f9e1c4599a0eb7f0240c8ce88b2bc5ca6f824ef994b7604a000b8f57d358f170 (of everything below the line)

---

## Summary

Release **Crossbar.io 26.12.1**, the last package of the coordinated 26.12.1 release. The other
five are on PyPI: ``txaio``, ``autobahn``, ``zlmdb``, ``cfxdb`` and ``xbr`` 26.12.1.

All changes for this release are on ``master``. What remains is the release commit, the tag and
publishing. This text replaces the one of 2026-12-16.

## Highlights

**WAMP-Cryptosign2**

- New authentication method ``cryptosign2``, and ``cryptosign2-proxy`` for proxy workers. It
  closes [wamp-proto#585](https://github.com/wamp-proto/wamp-proto/issues/585)
  (GHSA-c6c2-36h5-gwm3) by design (#2431, #2438).
- It is the default for router-to-router links, for proxy connections to backend routers (#2458)
  and for the management uplink of edge nodes (#2455).
- A node with legacy ``cryptosign`` in its configuration does not start without
  ``--insecure-legacy`` (#2454): one legacy use weakens WAMP-Cryptosign2 on the whole node.

**Router-to-router links and proxies**

- Identities are forwarded correctly and only by links (#2132, #2369, #2475), and errors of calls
  over a link reach the caller (#2467).
- Backend routers authenticate proxy nodes by their public key (#2465).
- ``anonymous-proxy`` is only accepted on Unix domain sockets (#2468).
- The role ``trusted`` is only for sessions of Crossbar.io itself (#2370).

**Installation**

- NumPy and the database are optional, as ``crossbar[db]`` (#2429). Without them, a router also
  runs on PyPy 3.12.
- Python 3.12 or later: CPython 3.12 to 3.15, PyPy 3.12. CPython 3.11 and PyPy 3.11 are dropped.

## Before upgrading

The changelog marks behaviour changes with ⚠. These can keep a node from starting, or change what
applications see:

| Configuration or use | What to do |
|---|---|
| Legacy ``cryptosign``, ``cryptosign-proxy``, or a link with ``authmethod: "cryptosign"`` | Migrate to ``cryptosign2``, or start with ``--insecure-legacy`` meanwhile |
| ``anonymous-proxy`` on TCP | Use ``cryptosign2-proxy`` |
| Role ``trusted`` for clients, components or the HTTP bridge | Use an ordinary role of the realm |
| Edge nodes before 26.12.1 with a master node 26.12.1 | See the changelog entry of #2455 |
| Calls over a link which fail | Applications now get the error, before it was the result ``None`` |

## Not in this release

Known, and planned for later: #2469, #2470, #2477, #2487, #2488.

## Steps

- [ ] Choose the codename for 26.12.
- [ ] Release commit: version ``26.12.1``, codename, ``uv.lock`` with the 26.12.1 packages from
      PyPI, ``docs/releases.rst``, and a final review of the changelog.
- [ ] CI is green, land on ``master``.
- [ ] Tag ``v26.12.1`` (maintainer, on the dev PC) and approve the ``pypi`` environment.
- [ ] Verify the release: provenance on PyPI, and the smoke tests below with the published wheel.
- [ ] Next development version on ``master``.

## Acceptance

- ``crossbar`` 26.12.1 is on PyPI, published with Trusted Publishing.
- It installs in a clean environment: ``crossbar[db]`` on CPython, and ``crossbar`` on PyPy 3.12.
  ``crossbar version`` runs in both.
- With the published wheel, a client authenticates with ``cryptosign2``, and two nodes link with
  ``cryptosign2``.

_Note: This issue was drafted with AI assistance (Claude Code)._


---

## Comments at freeze (0)

