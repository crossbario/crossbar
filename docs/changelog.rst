:tocdepth: 1

.. _changelog:

Changelog
=========

26.12.2
-------

* **⚠ behaviour change**: static authorization now allows a pattern-based subscription or registration only if the action is allowed for all URIs the pattern matches. Clients which use a broad pattern may now get ``wamp.error.not_authorized``: the log of the router worker names the rule, see :doc:`Authorization <Authorization>` (`#2505 <https://github.com/crossbario/crossbar/issues/2505>`_)
* fix: cached authorizations now take the matching policy (``match``) into account (`#2505 <https://github.com/crossbario/crossbar/issues/2505>`_)
* **⚠ behaviour change** (new): at most 100 requests of a session can wait for a dynamic authorizer, and more are rejected with ``wamp.error.authorization_failed``. The new attribute ``max_pending_authorizations`` of a role changes that (`#2504 <https://github.com/crossbario/crossbar/issues/2504>`_)
* fix: a request which still waits for a dynamic authorizer when the session ends does not have any effect any more (`#2504 <https://github.com/crossbario/crossbar/issues/2504>`_)
* **⚠ behaviour change** (fix): a killed session (``wamp.session.kill``, ``wamp.session.kill_by_authid`` and ``wamp.session.kill_by_authrole``) is cut off right away: it is removed from the router, and its connection is dropped. The client does not get a ``GOODBYE`` with ``reason`` and ``message`` any more. This also cuts the connection of a client behind a proxy worker, and a client of a proxy worker when the router worker is gone. As in the WAMP specification, the session of the caller is never killed (`#2503 <https://github.com/crossbario/crossbar/issues/2503>`_)
* **⚠ behaviour change** (fix): a client gets one attempt to authenticate per connection. After an ``ABORT`` in the opening handshake, for example when authentication was denied, a router or proxy worker now closes the connection, and drops it if the client has not closed it after 5 seconds. A message which is not expected, like a second ``AUTHENTICATE``, is answered with ``wamp.error.protocol_violation``. A client which wants to try again has to connect again (`#2502 <https://github.com/crossbario/crossbar/issues/2502>`_)
* **⚠ behaviour change** (new): the connection is dropped if a client has not joined a realm within 30 seconds, including authentication. The new option ``login_timeout`` (in ms) of WebSocket and RawSocket transports changes that, and ``0`` disables it (`#2502 <https://github.com/crossbario/crossbar/issues/2502>`_)
* **⚠ behaviour change** (security): static authorization now considers all permission rules of a role which match a URI. Before, a rule could hide another one, so that an action was allowed although a rule denies it: of two wildcard rules with the same part before the first wildcard only the last one was used, a wildcard rule which did not match could hide a shorter one which did, and a rule for a URI could hide the rule for a prefix of it. Wildcard rules with an uppercase letter were ignored. Now an exact rule wins over a wildcard rule, and a wildcard rule over a prefix rule, in any order of the rules, see :doc:`Authorization`. Please check roles with overlapping rules: rules which had no effect before are now used, also those which allow an action (`GHSA-8656-j22x-xh28 <https://github.com/crossbario/crossbar/security/advisories/GHSA-8656-j22x-xh28>`__, `#2499 <https://github.com/crossbario/crossbar/issues/2499>`_)
* fix: the release notes link to the GitHub release of 26.12.1, and not only to its tag (`#2495 <https://github.com/crossbario/crossbar/issues/2495>`_)

26.12.1
-------

* fix (security, **critical**): with ``cryptosign-proxy``, a router worker accepted a connecting proxy node by its public key alone, without proof that it holds the private key. Whoever could reach such a transport could join under any identity and role, also as ``trusted`` (`GHSA-pvj9-3qr9-5832 <https://github.com/crossbario/crossbar/security/advisories/GHSA-pvj9-3qr9-5832>`__). Affected are the releases 20.4.2 to 26.11.1 with ``cryptosign-proxy`` on a listening transport, which includes the router transports created by a master node. Upgrade the proxy nodes before the router nodes (`#2465 <https://github.com/crossbario/crossbar/issues/2465>`_, `#2370 <https://github.com/crossbario/crossbar/issues/2370>`_)
* **⚠ behaviour change** (security): ``crossbar start`` now **refuses to start** when legacy WAMP-Cryptosign (``authmethod: "cryptosign"`` / ``cryptosign-proxy``) is configured on any listening transport, or an ``rlink`` leg is configured with ``authmethod: "cryptosign"``, unless the new ``--insecure-legacy`` option is given. Legacy WAMP-Cryptosign re-exposes the pre-authentication node-key signing oracle (`wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`_, advisory ``GHSA-c6c2-36h5-gwm3``); because the node key is shared with WAMP-Cryptosign2, a single legacy ``cryptosign`` endpoint anywhere on a node voids the WAMP-Cryptosign2 router proof node-wide. A loud ``INSECURE / LEGACY`` banner names each offending location. ``--insecure-legacy`` is for migration, development and testing only. Migrate all principals to ``cryptosign2`` node-wide (see the :doc:`Security <Security>` page) (`#2454 <https://github.com/crossbario/crossbar/issues/2454>`_)
* new: the **edge→master management uplink** and the master's management-realm listener now authenticate with **WAMP-Cryptosign2**. This was the last client-direction leg on which the node Ed25519 key still signed via legacy ``cryptosign`` (leg **C3** of the node-key signing-oracle sweep in #2454): the master dynamic authenticator now resolves the node/user principal for ``cryptosign2`` exactly as it did for ``cryptosign``, the router-side WAMP-Cryptosign2 handler gained **dynamic** (and **function**) authenticator support — the follow-up deferred in #2431 — and the edge connecting side verifies the master's oracle-free router proof and signs its 64-byte detached CLIENT proof in-process with the node key (never client-chosen bytes). The uplink takes an optional ``trustroot`` pin of the master node key and a per-uplink ``authmethod`` opt-in under ``controller.fabric`` (default ``cryptosign2``; ``cryptosign`` only to migrate against a pre-#2455 master), with the same downgrade guard as ``rlink`` (a ``cryptosign2`` uplink never signs a legacy challenge). With C3 landed, a default Crossbar.io **master** node no longer configures legacy ``cryptosign`` anywhere and no longer needs ``--insecure-legacy`` (`#2455 <https://github.com/crossbario/crossbar/issues/2455>`_)
* **⚠ behaviour change** — the master's management-realm listener now offers **only** ``cryptosign2`` by default (it previously offered legacy ``cryptosign``). An edge node on 26.12.1 defaults to ``cryptosign2`` and connects unchanged, but a **pre-#2455 edge** (legacy ``cryptosign`` only) can no longer pair with a 26.12.1 master until it is upgraded. To migrate a mixed-version fleet, upgrade the edge nodes first, or temporarily add a legacy ``cryptosign`` auth block back on the master's management transport and start the master with ``--insecure-legacy`` for the transition (`#2455 <https://github.com/crossbario/crossbar/issues/2455>`_)
* new: the **proxy→backend connection** now authenticates with **WAMP-Cryptosign2** (``cryptosign2-proxy``) by default — leg **C4** of the node-key signing-oracle sweep in #2454, and the last proxy-side legacy ``cryptosign-proxy`` configuration. A proxy worker prefers ``cryptosign2-proxy`` over legacy ``cryptosign-proxy`` when connecting to a backend router; legacy ``cryptosign-proxy`` is kept as a negotiated fallback for a pre-#2458 backend in a mixed-version cluster, and a cryptosign2-proxy connection never downgrades to it silently. Managed (CFC) application-realm backend router transports and proxy connections are now generated with ``cryptosign2-proxy``. The backend authenticates the connecting **proxy node** with the full WAMP-Cryptosign2 handshake, and applies the client identity forwarded by the proxy only after the proxy has proven possession of a listed key. The backend's listening transport must therefore list the public keys of all proxy nodes under ``principals`` (``type: "static"``), which is checked at startup. ``channel_binding: "required"`` is supported on both sides of the connection. On this leg, too, the node keys only sign the structured, labeled WAMP-Cryptosign2 transcript. Legacy ``cryptosign-proxy`` authenticates the proxy node in the same order, using the legacy challenge-response: a proxy from an earlier release cannot answer it, so when upgrading a cluster which uses ``cryptosign-proxy``, upgrade the proxy nodes before the backend nodes, and then migrate to ``cryptosign2-proxy``. A proxy connection which would use ``cryptosign-proxy`` now requires ``--insecure-legacy``, too (`#2458 <https://github.com/crossbario/crossbar/issues/2458>`_, `#2465 <https://github.com/crossbario/crossbar/issues/2465>`_)
* new: **WAMP-Cryptosign2** — a new public-key authentication method (``cryptosign2``, and ``cryptosign2-proxy`` for proxy workers) that **structurally** closes the pre-authentication node-key signing oracle (`wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`_, advisory `GHSA-c6c2-36h5-gwm3 <https://github.com/crossbario/crossbar/security/advisories/GHSA-c6c2-36h5-gwm3>`__, High for a node that connects to other nodes with its key), for which 26.11.1 shipped only an interim defense in depth (the #2037 entries below). Each party signs a **labeled, structured transcript** (a protocol/role label, both nonces, both public keys, and the channel-binding type and id — length-prefixed and SHA-256 hashed) instead of opaque bytes: the router proof is **oracle-free** (the node key only ever signs a transcript the router constructs itself, never client-chosen bytes), a mandatory per-session client nonce blocks replay, and the channel-binding type and id are hashed in so nothing is malleable to strip or substitute. Router-to-router (``rlink``) links default to ``cryptosign2`` with TLS 1.3 + ``tls-exporter`` channel binding and carry an optional ``trustroot`` pin of the remote node key; a per-endpoint policy admits ``cryptosign2`` only, legacy ``cryptosign`` only, or both for migration. Raises the dependency floor to ``autobahn[all]>=26.12.1.dev0`` (which provides the ``AuthCryptoSign2`` client authenticator and the wire types). Documented in :doc:`Cryptosign Authentication <Cryptosign-Authentication>` and the new :doc:`Security <Security>` page (`#2431 <https://github.com/crossbario/crossbar/issues/2431>`_, `#2438 <https://github.com/crossbario/crossbar/issues/2438>`_)
* note (security): **WAMP-Cryptosign2 is safe only when used node-wide.** Because the node Ed25519 key is shared across the legacy ``cryptosign`` and the new ``cryptosign2`` handlers, leaving **any** legacy ``cryptosign`` auth method configured anywhere on a node re-exposes the ``wamp-proto#585`` signing oracle, which forges the ``cryptosign2`` router proof node-wide — enabling ``cryptosign2`` only on ``rlink`` listeners while legacy ``cryptosign`` remains on application listeners is **not** sufficient. TLS channel binding and a TLS 1.3 minimum are recommended defence-in-depth but do **not** by themselves mitigate the legacy-``cryptosign`` oracle. Migrate all principals to ``cryptosign2`` node-wide. This hardening was validated by **AI Gladiators**, the first published autonomous-AI-agent security competition series on Crossbar.io (with WAMP realm isolation as the property under test): the node-wide ``cryptosign2`` configuration resisted the full authorized red-team, including Fable 5.2, while the legacy and partially migrated configurations were defeated. The competition definition (`crossbar-v2 <https://github.com/ai-gladiators/ai-gladiators-competitions/blob/main/competitions/crossbar-v2.md>`_) and the open two-node target (`two-node <https://github.com/ai-gladiators/ai-gladiators-targets/tree/main/targets/crossbar/two-node>`_) are public. A new :doc:`Security <Security>` page documents the defense-in-depth chain and the hardened posture; the required ``--insecure-legacy`` opt-in at startup is described above, see `#2454 <https://github.com/crossbario/crossbar/issues/2454>`_ (`#2449 <https://github.com/crossbario/crossbar/issues/2449>`_)
* new: NumPy, cfxdb and the database/persistence + edge/master/network features are now an **optional** install, moved to a ``crossbar[db]`` extra. The community/standalone WAMP router — routing, authentication, WebSocket/RawSocket, the memory and **file**-backed cookie stores, and in-memory event history + call queue — needs none of them and runs **NumPy-free**, so a base ``pip install crossbar`` now installs and runs on **PyPy 3.12**, for which NumPy ships no wheel (`numpy/numpy#33613 <https://github.com/numpy/numpy/issues/33613>`_). Install ``crossbar[db]`` (CPython) to enable the LMDB database-backed cookie store, the persistent cfxdb realm store (event history + call queue), and the edge / master / network personalities (XBR market maker, CFC management realm, XBR network node). ``router/cookiestore.py`` now imports NumPy and cfxdb lazily and fails loud with an actionable *"install crossbar[db]"* error when ``cookie.store.type = "database"`` is configured without the extra, instead of an import-time failure or silent fallback. This builds on zlmdb and xbr becoming NumPy-optional (crossbario/zlmdb#224, crossbario/wamp-xbr#238), which stay in the base install because they are NumPy-free (`#2429 <https://github.com/crossbario/crossbar/issues/2429>`_)
* other: runtime support moves to **Python 3.12+** — ``requires-python>=3.12``, trove classifiers ``-3.11 +3.15``, bump to 26.12.1.dev1. The last release supporting CPython 3.11 / PyPy 3.11 is the 26.11.x line. Part of the fleet-wide Python 3.12 + CPython 3.15 propagation (crossbario/autobahn-crossbar-fleet#37; mirrors autobahn-python #1963, zlmdb #221, cfxdb #161, wamp-xbr #238) (`#2429 <https://github.com/crossbario/crossbar/issues/2429>`_)
* **⚠ behaviour change** (security): only router-to-router links (``rlink``) may send ``forward_for``, the list of sessions a message was forwarded for. Before, any client allowed to call or publish could name another session there, which was then disclosed as the caller or publisher, and a callee could do the same in its result. Such messages are now rejected with ``wamp.error.not_authorized``. A link is recognized by the ``authrole`` ``rlink``, which can only be assigned by ``cryptosign2`` (or legacy ``cryptosign``, for migration) for the ``static`` principals of a router worker's transport. Used anywhere else in a node configuration, the role name is refused at startup. **Nodes that accept links under another role must rename that role to** ``rlink`` (`#2369 <https://github.com/crossbario/crossbar/issues/2369>`_)
* fix: router-to-router links (``rlink``) now forward calls and events also when ``disclose`` is off (the default). Before, events did not arrive, and calls failed with ``Internal error attempting rlink forwarding``. Links always receive the originating session, while ``disclose`` for the role of the caller or publisher only controls what a client receives: ``caller*`` / ``publisher*``, and ``forward_for`` with the sessions of the links on the way. For a message that arrives over a link, the setting for the role ``rlink`` on the receiving node applies. This may be split into separate options for the originating session and for the links in a future release (`#2475 <https://github.com/crossbario/crossbar/issues/2475>`_)
* fix (security): with ``disclose`` off, other subscribers on a node could receive the identity of the publisher when a link opened by that node forwards the event (``forward_remote_events``, on by default). Also, ``disclose`` of the role ``rlink`` now applies to the messages arriving over a link opened by the node itself. If the realm has no such role, the identity is disclosed as before (`#2475 <https://github.com/crossbario/crossbar/issues/2475>`_)
* **⚠ behaviour change** (security): calls and events from a link without ``forward_for`` are rejected, as the link itself would be taken for the caller or publisher (`#2475 <https://github.com/crossbario/crossbar/issues/2475>`_)
* **⚠ behaviour change** (security): a router or proxy worker now accepts ``anonymous-proxy`` only on endpoints of type ``unix``. This method applies the client identity which a proxy forwards without authenticating the proxy, so on TCP anyone who could connect could choose the identity. A node configured this way does not start: use ``cryptosign2-proxy`` on TCP (`#2468 <https://github.com/crossbario/crossbar/issues/2468>`_)
* **⚠ behaviour change** (security): the ``authrole`` ``trusted`` is now only for the sessions of Crossbar.io itself, which may do anything. Before, a client could get it from the ``auth`` configuration of a transport, from a dynamic authenticator, or from a proxy that asked for it, and so could a component embedded in a router worker and the HTTP bridge. Authentication now denies it with ``wamp.error.not_authorized``, also for a session restored from a cookie, and a node with this role in its configuration does not start: use an ordinary role of the realm with the permissions needed. As ``authenticator-role`` of a router worker it is still allowed (`#2370 <https://github.com/crossbario/crossbar/issues/2370>`_)
* other: the controllers of a master node, which run in container workers, now join with the role ``user-backend`` instead of ``trusted`` (`#2370 <https://github.com/crossbario/crossbar/issues/2370>`_)
* **⚠ behaviour change** (fix): a call over a router-to-router link (``rlink``) that fails now returns the error to the caller. Before, the caller got a successful result ``None``, for example when the procedure refused the request, so applications will now see errors that were hidden. Errors of the procedure or of the other router are passed on unchanged (`#2467 <https://github.com/crossbario/crossbar/issues/2467>`_)
* **⚠ behaviour change** (fix): when a router-to-router link is lost during a call, the caller gets ``wamp.error.network_failure``: the procedure may or may not have been executed. Before, it got the result ``None``, or ``wamp.error.canceled``, depending on which node had opened the link. If an ordinary callee disconnects during a call, the error is still ``wamp.error.canceled``, as the WAMP specification requires (`#2467 <https://github.com/crossbario/crossbar/issues/2467>`_)
* fix: the caller of a procedure called over a router-to-router link (``rlink``) is now disclosed with its own ``authid``. Before, the callee got the caller's ``authrole`` in ``caller_authid``, so all callers with the same role looked like one user. Events were not affected (`#2132 <https://github.com/crossbario/crossbar/issues/2132>`_)
* fix: action traces of a router worker now record the ``authrole`` of a responder. Before, they had its ``authid`` in that field (`#2132 <https://github.com/crossbario/crossbar/issues/2132>`_)
* fix: the router now completes the cleanup for a session which leaves, also if the connection of the other side of a pending call is already closed. Before, the cleanup could stop with ``Disconnected`` (`#1850 <https://github.com/crossbario/crossbar/issues/1850>`_)
* new: Crossbar.io 26.12.1 "Move On Up" release. ``uv.lock`` now has the coordinated 26.12.1 releases of ``txaio``, ``autobahn``, ``zlmdb``, ``cfxdb`` and ``xbr`` from PyPI (`#2444 <https://github.com/crossbario/crossbar/issues/2444>`_)
* note (security): two advisories mentioned for 26.11.1 are still deferred to a later release. ``GHSA-8656-j22x-xh28`` (Medium): of two wildcard permission rules of a static role with the same part before the first ``..``, only the last one is used, so do not rely on such a rule to deny access. ``GHSA-m8p5-v7vp-629p``: authentication with ``trustroots`` stays disabled, as in 26.11.1 (`#2444 <https://github.com/crossbario/crossbar/issues/2444>`_)

26.11.1
-------

* new: Crossbar.io 26.11.1 release — finalize the version and release notes and raise the WAMP group dependency floors to the coordinated 26.11.1 releases: ``txaio>=26.11.1``, ``zlmdb>=26.11.1``, ``cfxdb>=26.11.1`` and ``xbr>=26.11.1`` (``autobahn[all]>=26.11.2`` is already the floor, for the ``tls-exporter`` channel binding). ``uv.lock`` is relocked, moving those four siblings to 26.11.1 and nothing else. All five WAMP group packages are published to PyPI with GitHub Trusted-Publishing provenance (PEP 740 attestations) (`#2425 <https://github.com/crossbario/crossbar/issues/2425>`_)
* fix (security): default Flask ``DEBUG`` to off in the standalone XBR Network onboarding web app (``crossbar.network._web``) — GHSA-wg77-wwvp-h2pp, CWE-489. The app is served only through a Twisted ``WSGIResource`` and never mounts Werkzeug's interactive debugger console (that console is installed only by ``app.run(debug=True)`` / ``run_simple(use_debugger=True)``, neither of which this app uses), so hardcoding ``DEBUG=True`` was defense-in-depth hygiene, not the unauthenticated RCE the report claimed; the ``--debug`` flag (default off) still enables it on demand. The module is the ``network`` personality, not the WAMP router, and is not importable in a default install. A source-guard test prevents the regression (`#2425 <https://github.com/crossbario/crossbar/issues/2425>`_)
* fix (security): WAMP-Cryptosign authentication on a realm configured with ``trustroots`` now **fails closed** — it denies a client-supplied certificate chain instead of deriving the client's identity (delegate address, authrole ``user``) from a chain whose per-certificate signatures are never verified and whose link to the configured root CA is only a client-chosen, public issuer address. Previously a client could authenticate as **any** delegate address (``GHSA-m8p5-v7vp-629p``, CWE-290/295/347). Channel binding does **not** mitigate this: the client legitimately proves possession of its own key, and the forgery is in the identity the unverified chain claims for that key, so ``channel_binding: "required"`` is not a workaround. Realms using ``principals`` (not ``trustroots``) were never affected. This is an interim fail-closed guard; the full fix — verify the EIP712 certificate chain (signatures and chain-to-root) and bind the delegate certificate's ``csPubKey`` to ``authextra.pubkey``, which also needs changes in ``xbr`` — is tracked for a later release (`#2425 <https://github.com/crossbario/crossbar/issues/2425>`_)
* note (security): two advisories are **knowingly deferred to a later release** (not 26.11.1), and documented here for transparency: ``GHSA-c6c2-36h5-gwm3`` (Low) — the *structural* fix for the pre-authentication node-key signing oracle, i.e. the ``wamp-proto#585`` protocol change; the 32-byte challenge limit and ``channel_binding: "required"`` shipped in this release (see below, #2037) are the interim defense in depth. And ``GHSA-8656-j22x-xh28`` (Medium, CWE-863) — a static wildcard permission-rule trie-key collision (``perms.uri[:index("..")]``) under which a later wildcard rule with the same fixed prefix can shadow an explicit RPC deny in a static role
* new: Crossbar.io 26.11 release key (``crossbar-26-11.pub``) (`#2372 <https://github.com/crossbario/crossbar/issues/2372>`_)
* new: release codename for the **26.11 series — "Friendly Positive"** (`#2372 <https://github.com/crossbario/crossbar/issues/2372>`_)
* fix: drop the unused ``wsaccel`` dependency and relock ``uv.lock`` (removes wsaccel 0.6.7). Autobahn accelerates WebSocket with its own NVX extension (CFFI, also on PyPy) and no longer uses wsaccel, which has no wheel for CPython 3.14, so installing Crossbar.io on CPython 3.14 needed a C compiler (`#2372 <https://github.com/crossbario/crossbar/issues/2372>`_)
* other: require ``autobahn[all]>=26.10.2`` instead of listing Autobahn's extras one by one; it installs the same packages (`#2372 <https://github.com/crossbario/crossbar/issues/2372>`_)
* fix: ``crossbar version`` reports whether Autobahn's WebSocket UTF-8 validator and XOR masker use NVX (``autobahn-nvx``) or pure Python (``autobahn-python``, also with ``AUTOBAHN_USE_NVX=0``). The XOR masker line inspected a class shared by all implementations and never showed NVX (`#2372 <https://github.com/crossbario/crossbar/issues/2372>`_)
* fix: relock ``uv.lock`` to brotli 1.2.1 and brotlicffi 1.2.1.0 (from 1.2.0 / 1.2.0.0), the first versions with the fix for **CVE-2026-111497**, an out-of-bounds write in the brotli decoder (crossbario/autobahn-python#2024). The router's WebSocket transports do not use brotli (they accept only permessage-deflate), but ``requests`` / urllib3 and aiohttp decode brotli-compressed HTTP responses when brotli is installed, and native WAMP components can use Autobahn's permessage-brotli. Installs resolved with pip already got the fixed versions; existing environments need an upgrade (`#2379 <https://github.com/crossbario/crossbar/issues/2379>`_)
* other: ``just check-typing`` passes again with ty 0.0.98 and later: ty 0.0.97 renamed the rule ``unresolved-import`` to ``import-not-found``, and since 0.0.98 the old name in the ``--ignore`` list is reported as ``renamed-rule``, which failed the check. The recipe no longer probes ty for the name of the ``not-subscriptable`` rule (`#2383 <https://github.com/crossbario/crossbar/issues/2383>`_)
* other: the ``dev`` extra caps ``pytest<9.2``: with pytest 9.2.0, ``just test-pytest`` aborts at startup because pytest-tap 3.5 registers two options with the same dest ``tap_stream`` (python-tap/pytest-tap#139, fixed upstream but not released yet). The cap is removed once a fixed pytest-tap is released (`#2383 <https://github.com/crossbario/crossbar/issues/2383>`_)
* fix: raise the dependency floors to ``twisted>=26.10.0`` and ``autobahn[all]>=26.11.1`` and relock ``uv.lock``. Twisted 26.10.0 fixes 7 advisories, among them the **HTTP/2 Rapid Reset** denial of service (CVE-2023-44487) in ``twisted.web``'s HTTP/2 server and **header-value request smuggling** in ``HTTPChannel`` (CVE-2026-115877); autobahn 26.11.1 fixes ``GHSA-2gqc`` (WebSocket opening handshake header smuggling, `#2379 <https://github.com/crossbario/crossbar/issues/2379>`_). The previous lock pinned Twisted 26.4.0 and autobahn 26.10.2 (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* fix: lift the caps ``idna<2.6``, ``h2<4.0.0``, ``hyperframe<6.0.0`` and ``priority<2.0``. They were the versions frozen in ``requirements-pinned.txt`` in 2017, not real limits, and held back the fixes for CVE-2024-3651 / CVE-2026-45409 (idna), CVE-2025-57804 (HTTP/2 request splitting) / CVE-2026-71554 (h2) and CVE-2026-59980 (hpack). The new floors are ``idna>=3.15``, ``h2>=4.4.1`` and ``hyperframe>=6.1.0`` (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* fix: security floors on further direct dependencies with known advisories, so that ``pip install crossbar`` (which does not use the lock) cannot resolve a vulnerable version either: ``cryptography>=50.0.0``, ``pyasn1>=0.6.5``, ``ujson>=5.13.0``, ``werkzeug>=3.1.9``, ``flask>=3.1.3``, ``requests>=2.33.0``, ``pynacl>=1.6.2``, ``pygments>=2.20.0``, ``mistune>=3.3.0``. New tests check the floors in the package metadata, in ``uv.lock`` (also for the transitive hpack, msgpack, ecdsa and certifi) and in the installed environment (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* other: ``just update-uvlock`` now upgrades the lock (``uv lock --upgrade``) to the latest releases allowed by the bounds in ``pyproject.toml``. Plain ``uv lock`` kept every existing pin, so the lock had fallen months behind; this relock moves 163 of 267 locked packages (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* other: CI tests the lock: new **Unit Tests from uv.lock** jobs (CPython 3.11, PyPy 3.11) install exactly what ``uv.lock`` pins (``just install-dev-locked``, ``uv sync --frozen``), check before and after the tests that nothing moved (``just check-locked``), and gate the package build. The existing unit test jobs keep testing a fresh resolution from ``pyproject.toml`` (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* other: Dependabot ignores ``pytest>=9.2`` while the cap is in place, no longer ignores h2 / hyperframe / priority majors, and keeps the XBR / Ethereum stack (``eth-*``, ``hexbytes``, ``web3``) out of the grouped minor/patch PR. The dependency policy (follow latest stable, security floors, caps with reasons and exit conditions, what CI tests) is now described in one place, :doc:`uvlock` section "Dependency Policy" (`#2388 <https://github.com/crossbario/crossbar/issues/2388>`_)
* new: WAMP-Cryptosign **TLS channel binding** now uses ``tls-exporter`` (`RFC 9266 <https://www.rfc-editor.org/rfc/rfc9266.html>`_) on TLS 1.3, in addition to ``tls-unique`` (RFC 5929) on TLS 1.2. The router selects the binding type from the negotiated TLS version, validates the type the client requests against that version, and folds the channel ID into the WAMP-Cryptosign challenge signature. Router-to-router links, the node management uplink and the ``crossbar shell`` client select the version-correct binding the same way. Raises the dependency floor to ``autobahn[all]>=26.11.2`` (the version that produces and consumes ``tls-exporter``) and relocks ``uv.lock``. Channel binding is documented in :doc:`Cryptosign Authentication <Cryptosign-Authentication>` (`#2037 <https://github.com/crossbario/crossbar/issues/2037>`_)
* new: TLS listening endpoints accept a ``min_version`` option (``"1.2"`` or ``"1.3"``, default ``"1.3"``) on ``endpoint.tls``. The default keeps Crossbar.io **TLS 1.3 only** (as since #2325); set ``"1.2"`` to also accept TLS 1.2. The one common reason to do so is WAMP-Cryptosign channel binding with autobahn/asyncio clients: the Python standard library ``ssl`` module exposes only ``tls-unique`` and cannot channel-bind on TLS 1.3, so such a client needs TLS 1.2 to bind. Documented in :doc:`Transport Endpoints <Transport-Endpoints>` (`#2037 <https://github.com/crossbario/crossbar/issues/2037>`_)
* new: WAMP-Cryptosign accepts a ``channel_binding`` option (``"required"`` or ``"optional"``, default ``"optional"``) under ``auth.cryptosign``. ``"required"`` denies any session that is not channel bound; the default ``"optional"`` keeps the previous behaviour (`#2037 <https://github.com/crossbario/crossbar/issues/2037>`_)
* fix: WAMP-Cryptosign rejects a client ``challenge`` in ``HELLO.authextra`` that is not exactly 32 bytes of valid hex, before the node key signs it. Together with ``channel_binding: "required"`` this is **defense in depth** for the pre-authentication signing oracle (`wamp-proto#585 <https://github.com/wamp-proto/wamp-proto/issues/585>`_): it raises the bar but does not by itself close the oracle (the router signs ``challenge XOR channel_id`` and the client controls the challenge, so the channel ID cancels); the full fix is the wamp-proto#585 protocol change (advisory ``GHSA-c6c2-36h5-gwm3``, Low) (`#2037 <https://github.com/crossbario/crossbar/issues/2037>`_)
* **⚠ behaviour change** — a Crossbar.io router on TLS 1.3 now uses ``tls-exporter`` for WAMP-Cryptosign channel binding; a peer running an older Crossbar.io or ``autobahn < 26.11.2`` still uses ``tls-unique`` on the same connection, so the two derive different channel IDs, the WAMP-Cryptosign signature does not verify, and authentication **fails closed** (Deny). This affects only connections using WAMP-Cryptosign channel binding, including router-to-router links. Upgrade both ends together (`#2037 <https://github.com/crossbario/crossbar/issues/2037>`_)

26.10.1
-------

* new: Crossbar.io 26.10.1 release: version, changelog and release notes (`#2356 <https://github.com/crossbario/crossbar/issues/2356>`_)
* other: WAMP fleet rollout chores, with no change to the shipped code: generated ``aspects.toml``, license headers and ``.cicd`` bumps (`#2302 <https://github.com/crossbario/crossbar/issues/2302>`_, `#2305 <https://github.com/crossbario/crossbar/issues/2305>`_, `#2307 <https://github.com/crossbario/crossbar/issues/2307>`_, `#2310 <https://github.com/crossbario/crossbar/issues/2310>`_, `#2313 <https://github.com/crossbario/crossbar/issues/2313>`_, `#2316 <https://github.com/crossbario/crossbar/issues/2316>`_)
* fix: raise the dependency floor to ``autobahn>=26.10.2`` and relock ``uv.lock`` (autobahn 26.10.1 → 26.10.2). Autobahn 26.10.2 fixes WAMP over TLS (crossbario/autobahn-python#2014): on Twisted WebSocket and RawSocket connections the router never had the TLS client certificate (it was read before the TLS handshake, and with pyOpenSSL 26.2.0 and later reading it failed), so **TLS client certificate authentication (authmethod ``tls``) denied every client**, on WAMP and MQTT transports, static and dynamic. New tests run a router on a real TLS endpoint over WebSocket and RawSocket, and the two MQTT TLS tests are enabled again (`#2360 <https://github.com/crossbario/crossbar/issues/2360>`_)
* **⚠ behaviour change** — the TLS channel ID ``tls-unique`` (autobahn 26.10.2) follows RFC 5929: the first TLS Finished message of the handshake, as Python's ``ssl`` module computes it, so WAMP-cryptosign with channel binding works between Crossbar.io and asyncio clients, and over RawSocket. Crossbar.io 26.10.1 and Twisted clients on autobahn 26.10.1 or older no longer agree on the channel ID over WebSocket, and neither do router-to-router links between Crossbar.io 26.10.1 and older versions. Only connections using WAMP-cryptosign channel binding are affected: upgrade both sides (`#2360 <https://github.com/crossbario/crossbar/issues/2360>`_)
* **⚠ behaviour change** — WAMP-cryptosign denies a client that requests channel binding (``channel_binding: "tls-unique"``) on a transport without a TLS channel ID, for example a non-TLS transport. The router dropped the binding silently and authenticated the client without it (`#2360 <https://github.com/crossbario/crossbar/issues/2360>`_)
* fix: dynamic TLS authenticators get the client certificate as ``details["transport"]["peer_cert"]``, and again also as ``details["transport"]["client_cert"]``, the key used before 2022 and read by the crossbar-examples authenticator, which therefore denied every client. ``peer_cert`` is documented in :doc:`Dynamic Authenticators <Dynamic-Authenticators>` (`#2360 <https://github.com/crossbario/crossbar/issues/2360>`_)
* fix: router-to-router links and the node management uplink request TLS channel binding only on a TLS transport, and sign the WAMP-cryptosign challenge with the channel ID of their own connection. The rlink read the channel ID of the router worker's connection to the node controller, and the management uplink never used one, so both always requested channel binding and then signed without it: over TLS the remote router denied them, and over a non-TLS transport they would be denied now (see above) (`#2360 <https://github.com/crossbario/crossbar/issues/2360>`_)
* new: coordinated WAMP **26.10.1 release train** — raise the dependency floor to ``autobahn>=26.10.1`` (fix for advisory ``GHSA-pjh6-c8mg-3x7m``), ``zlmdb>=26.10.1`` and ``xbr>=26.10.1``, and relock ``uv.lock``; ``txaio`` and ``cfxdb`` remain at 26.6.1 (`#2326 <https://github.com/crossbario/crossbar/issues/2326>`_)
* new: Crossbar.io 26.10 release key (``crossbar-26-10.pub``); the unreleased 26.9 key is removed (`#2326 <https://github.com/crossbario/crossbar/issues/2326>`_)
* new: release codename for the **26.10 series — "Poke The Bear"**, moved from the never-released 26.9 series (`#2326 <https://github.com/crossbario/crossbar/issues/2326>`_)
* fix: released packages carry their real build ID again: ``crossbar version`` showed the placeholder ``[19000101-0000000]``, because nothing stamped the build ID since the move from tox to just, and ``inject-build-id.py`` no longer matched the placeholder. The CI build job sets ``CROSSBAR_BUILD_ID`` (``YYYYMMDD-<git sha>``), ``just dist`` / ``build`` / ``build-sourcedist`` stamp it into ``_version.py`` before building, and CI checks that the wheel and the sdist carry it. Without ``CROSSBAR_BUILD_ID`` (local builds) the placeholder stays. The unused ``versions.sh`` and ``tox.ini.orig`` are removed (`#2231 <https://github.com/crossbario/crossbar/issues/2231>`_)
* new: ``just verify-pypi [version]`` verifies the PyPI provenance (PEP 740 attestations) of every file of a release, using the shared wamp-cicd script (``.cicd`` bumped to wamp-cicd ``79d4c1d``); ``pypi-attestations`` is part of the ``dev`` extra (on PyPy, its dependency ``rfc3161-client`` builds from source). The installation docs describe how to verify a release (`#2291 <https://github.com/crossbario/crossbar/issues/2291>`_)
* fix: drop the ``urllib3<1.27`` upper bound (relock: urllib3 1.26.20 → 2.8.0). Crossbar.io does not use urllib3 directly; the cap was carried over from ``requests``' own constraint of 2021 and kept crossbar on the end-of-life urllib3 1.26 line. The router's TLS listeners do not use urllib3 (`#2291 <https://github.com/crossbario/crossbar/issues/2291>`_)
* fix: two input checks never ran, because they tested a generator expression (always true) instead of ``all(...)``: the node management procedure ``get_workers`` now rejects a ``filter_types`` that is not a list of strings (a string such as ``"router"`` was split into its characters and matched no worker), and the XBR market maker's ``place_offer`` now rejects ``categories`` with keys or values that are not strings. **⚠ behaviour change**: such calls fail now instead of being accepted. ``just check-typing`` no longer ignores ty's ``redundant-condition`` rule (`#2290 <https://github.com/crossbario/crossbar/issues/2290>`_)
* new: report the LMDB format of Crossbar.io's databases. zLMDB 26.10.1 bundles two LMDB engines, and creates **new databases in LMDB 1.0 format** (on-disk data format v3), which LMDB 0.9 cannot read; existing databases (LMDB 0.9 format, data format v1) open in their own format and are never converted. **⚠ a database created by Crossbar.io 26.10.1 cannot be opened after a downgrade to Crossbar.io 26.7.1 or older**, nor by tools built on LMDB 0.9. ``crossbar version`` now lists both engines and marks the one for new databases (it showed only LMDB 0.9.36, which new databases do not use), and the database-backed realm store and cookie store log ``lmdb_format`` and ``lmdb_version`` when they open their database. New documentation page :doc:`LMDB Databases <LMDB-Databases>`, including how to convert a database (`#2320 <https://github.com/crossbario/crossbar/issues/2320>`_)
* fix: raise the dependency floor to ``twisted>=26.4.0`` and relock ``uv.lock`` (Twisted 25.5.0 → 26.4.0). With the locked Twisted 25.5.0 and pyOpenSSL 26.4.0, every **TLS Web transport** failed the TLS handshake (``ValueError: Context has already been used to create a Connection, it cannot be mutated again``): Twisted's Web ``Site`` offers ALPN, and Twisted before 26.4.0 set it on an already used pyOpenSSL context, which pyOpenSSL 26.2.0 and later refuse (twisted/twisted#12639). Installs resolved with pip already got Twisted 26.4.0. Twisted 26.4.0 also detects EOF correctly on OpenSSL 4 (`#2334 <https://github.com/crossbario/crossbar/issues/2334>`_)
* **⚠ behaviour change** — every listening transport caps the number of open connections on its listening port with the new option ``max_connections`` (default **50000**). A connection beyond the cap is closed right after accept, before any TLS, WebSocket or RawSocket handshake, and refusals are logged at most every 10 seconds. The option is set on WebSocket, RawSocket, Web, Universal and MQTT transports, next to ``endpoint``, and must be an integer > 0. Sizing rule: one router worker per CPU core, each serving about 50k concurrent WAMP-WebSocket-TLS connections (8 cores: about 400k, 64 cores: about 3.2M). Previously nothing bounded the number of connections, and the intended ``max_connections`` was never enforced (`#2324 <https://github.com/crossbario/crossbar/issues/2324>`_)
* **⚠ behaviour change** — TLS listening endpoints accept **TLS 1.3 only**. The minimum was TLS 1.1 (deprecated by RFC 8996), and the default TLS 1.2 cipher list included CBC suites with SHA-1. Clients that only speak TLS 1.2 or older can no longer connect; there is no option to allow older versions. The TLS 1.2 settings ``ciphers`` and ``dhparam`` are still accepted in the configuration, so existing node configurations keep working, but have no effect: the node logs that it ignores them and does not read the ``dhparam`` file. TLS connecting endpoints (outgoing connections) are unchanged (`#2325 <https://github.com/crossbario/crossbar/issues/2325>`_)
* fix: the node private key file ``key.priv`` is created with mode ``0600`` from the start. It was created with the default mode (typically ``0644``) and only ``chmod``-ed to ``0600`` afterwards, so other local users could briefly read the private keys on first generation. Key files are also never written through an existing file or a symlink at their path (`#2323 <https://github.com/crossbario/crossbar/issues/2323>`_)
* fix: a legacy node private key file without an Ethereum key (as created by Crossbar.io 21.x and older) no longer crashes the node on start (``RuntimeError: "private-key-eth" not found in keyfile``). The node now adds an Ethereum key to ``key.priv`` (replaced atomically, mode ``0600``) and re-creates ``key.pub`` with the matching ``public-adr-eth``. The node identity (the Ed25519 key) is unchanged, so existing trust in the node's public key keeps working (`#2172 <https://github.com/crossbario/crossbar/issues/2172>`_, `#2159 <https://github.com/crossbario/crossbar/issues/2159>`_)
* fix: the MQTT bridge parses packets again, and no longer depends on ``bitstring``. Since bitstring 4, ``BitStream.append()`` moves the read position to the end, so the parser discarded all received data and the bridge never parsed an incoming packet; bitstring 5.0.0 then removed ``BitStream`` altogether, so a fresh install failed on import. The MQTT packet encoding and decoding now use the standard library only (bitstring 4.4+ and 5 also require ``tibs``, a Rust extension without PyPy wheels). The 44 MQTT protocol tests skipped in #2119 are enabled again and pass (`#2321 <https://github.com/crossbario/crossbar/issues/2321>`_)
* fix: MQTT clients get a WAMP session again. Since Crossbar.io 22.4.1 the router session refused the MQTT bridge's transport (``AssertionError: unexpected router transport type``), so no MQTT client could connect, and a disconnect then logged ``'RouterSession' object has no attribute '_pending_session_id'``. Also fixed: an MQTT "last will" is published again (it was registered the wrong way round and never sent), and a Universal transport over TLS without a ``web`` part no longer fails every TLS handshake (``acceptableProtocols()`` returned ``None`` instead of an empty list). The six MQTT ↔ WAMP tests, disabled since 2017, are enabled again; four pass, and the two TLS client-certificate tests (authmethod ``tls``) are enabled by #2360 (`#2048 <https://github.com/crossbario/crossbar/issues/2048>`_)
* new: Adopt the contribution workflow shared by all WAMP projects: ``CONTRIBUTING.md``, the pull request template and ``.audit/README.md`` are deployed byte-identically from wamp-cicd (GitHub issue first, red → green tests, AI-assistance disclosure) and kept in sync by a CI drift check; project-specific notes moved to a new ``DEVELOPMENT.md``. ``.cicd`` and ``.ai`` are pinned to the same commits across the WAMP fleet, and the shared workflow recipes (``just where``, ``new-branch``, ``publish``, ``land``) are imported; the release meta-recipe ``publish`` is renamed ``publish-release`` (#2288)

26.7.1
------

* new: release codename for the **26.7 series — "Shields Up"** — this release raises the router's shields against oversized and decompression-bomb payloads (`#2254 <https://github.com/crossbario/crossbar/issues/2254>`_)
* new: coordinated WAMP **26.7.1 release train** — pin ``autobahn>=26.7.1`` for the WebSocket permessage-deflate decompression-bomb fix (advisory ``GHSA-hxp9-w8x3-p566``) and relock ``uv.lock`` to the coordinated set (autobahn 26.7.1, zlmdb 26.7.1); ``cfxdb`` and ``txaio`` remain at 26.6.1 (`#2250 <https://github.com/crossbario/crossbar/issues/2250>`_)
* **⚠ behaviour change** — ``max_message_size`` now **defaults to 16 MB** (``2**24``) on **both** the WebSocket and RawSocket transports (secure by default). Previously the WebSocket default was ``0`` (unlimited) while RawSocket already defaulted to 16 MB, so a WebSocket transport that did not set the option accepted messages of any size — leaving the router unbounded by default and the ``GHSA-hxp9-w8x3-p566`` protection effectively opt-in. Messages larger than 16 MB on a WebSocket transport with no explicit ``max_message_size`` are now rejected (close code 1009, ``MESSAGE_TOO_BIG``). Set ``max_message_size`` explicitly if you need more — ``0`` allows any size, and WebSocket permits up to 64 MB (RawSocket cannot exceed 16 MB by protocol) (`#2251 <https://github.com/crossbario/crossbar/issues/2251>`_)
* fix: range-validate WebSocket ``max_frame_size`` (``[0, 64 MB]``, ``0`` = unlimited). It was type-checked only, so a negative value passed ``crossbar check`` and — because autobahn enforces frames with ``0 < maxFramePayloadSize < length`` — silently *disabled* the frame limit instead of tightening it (`#2253 <https://github.com/crossbario/crossbar/issues/2253>`_)
* fix: accept ``max_message_size: 0`` (= unlimited) on WebSocket transports, matching the documented "0 = allow any size"; the range validator previously rejected ``0`` (`#2254 <https://github.com/crossbario/crossbar/issues/2254>`_)
* fix: validate RawSocket ``max_message_size`` over its actual protocol range ``[512, 16 MB]`` with a dedicated validator. It previously reused the WebSocket-shaped ``[1, 64 MB]`` check, so a RawSocket config with ``max_message_size`` below 512 or above 16 MB passed ``crossbar check`` but then raised ``AssertionError`` at transport start (autobahn's factory asserts the WAMP RawSocket handshake range ``2**(9+n)``, i.e. ``[512, 16 MB]``). Also corrects ``docs/RawSocket-Transport.rst``: the documented range (``1–64 MB``) and default (``128 kB``) were both wrong — the real default is 16 MB (`#2252 <https://github.com/crossbario/crossbar/issues/2252>`_)
* fix: validate WebSocket ``compression`` transport configuration. ``check_websocket_compression()`` was an empty stub yet wired into ``check_websocket_options()``, so unknown codecs, unknown or mis-typed deflate attributes and out-of-range ``request_max_window_bits`` / ``max_window_bits`` / ``memory_level`` were all silently accepted and only surfaced (if at all) as a run-time error deep inside the compression backend (`#2250 <https://github.com/crossbario/crossbar/issues/2250>`_)
* new: functional test asserting the router rejects a decompression ("zip") bomb — a payload tiny on the wire but inflating far past the transport's ``max_message_size`` — on its *uncompressed* reassembled size (close code 1009). Verified a genuine regression test: it fails against autobahn < 26.7.1 and passes against 26.7.1 (`#2250 <https://github.com/crossbario/crossbar/issues/2250>`_)
* docs: clarify the ``max_frame_size`` (on-the-wire, per-frame) versus ``max_message_size`` (reassembled and decompressed, per-message) semantics on the WebSocket and RawSocket transports, and document ``max_message_size`` as the decompression-bomb guard in the WebSocket Compression docs (`#2250 <https://github.com/crossbario/crossbar/issues/2250>`_)

26.6.1
------

* docs: document the test-driven Bug Fix Workflow and the PR AI-assistance disclosure (audit file) requirement in ``CONTRIBUTING.md``; refresh stale ``tox`` references to ``just`` (`#2152 <https://github.com/crossbario/crossbar/issues/2152>`_)
* fix: ``crossbar version`` now reports the LMDB version from the binding vendored in zlmdb (the line was blank on clean installs, which have no top-level ``lmdb``); LMDB is now shown nested under zLMDB (`#2156 <https://github.com/crossbario/crossbar/issues/2156>`_)
* new: ``crossbar version`` reports the vendored FlatBuffers version for both data-in-transit (autobahn) and data-at-rest (zlmdb), nested under their respective packages, so an admin can verify which version is active and that both agree (`#2156 <https://github.com/crossbario/crossbar/issues/2156>`_)
* new: per-release codenames (e.g. Crossbar.io 26.6.1 — "Resistance Is Futile"), shown in the ``crossbar version`` banner (`#2227 <https://github.com/crossbario/crossbar/issues/2227>`_)
* fix: filter the benign NumPy 1.x/2.x ABI notice printed by bjdata's C extension (autobahn's UBJSON backend) under NumPy 2.x, so it no longer pollutes ``crossbar`` CLI output (short-term shim until bjdata ships a NumPy 2.x build) (`#2227 <https://github.com/crossbario/crossbar/issues/2227>`_)
* fix: use an absolute path for the verified artifact download in ``release.yml`` so the development/production release jobs find ``dist/`` (`#2227 <https://github.com/crossbario/crossbar/issues/2227>`_)
* new: coordinated WAMP **26.6.x release train** — pin the coordinated dependency floor: ``autobahn>=26.6.2`` (cryptosign import fix), ``txaio>=26.6.1``, ``zlmdb>=26.6.1``, ``cfxdb>=26.6.1``, ``xbr>=26.6.1`` (`#2224 <https://github.com/crossbario/crossbar/issues/2224>`_)
* new: track the application ``uv.lock`` for reproducible builds (`#2224 <https://github.com/crossbario/crossbar/issues/2224>`_)
* new: Crossbar.io 26.6 release key (``crossbar-26-6.pub``)
* fix: CI/CD release publishes the exact artifacts built and verified in the ``main`` workflow (download-artifact-verified) instead of rebuilding, preserving the chain of custody (`#2224 <https://github.com/crossbario/crossbar/issues/2224>`_)
* fix: converge release Discussions posting on the shared ``release-post-comment.yml`` (category resolved by name) (`#2224 <https://github.com/crossbario/crossbar/issues/2224>`_)
* new: sync shared ``.ai`` and ``.cicd`` submodules to the group-wide canonical revisions (`#2224 <https://github.com/crossbario/crossbar/issues/2224>`_)
* fix: add missing ``@inlineCallbacks`` decorator on ``RouterWebServiceWebhook.create()`` (`#2164 <https://github.com/crossbario/crossbar/issues/2164>`_)
* fix: add missing ``@inlineCallbacks`` decorator on ``MarketMaker.revoke_offer()`` (`#2164 <https://github.com/crossbario/crossbar/issues/2164>`_)
* fix: replace deprecated ``pkg_resources`` with ``importlib.resources`` in test code (`#2167 <https://github.com/crossbario/crossbar/issues/2167>`_)
* new: add ``bump-dev`` justfile recipe for auto CalVer versioning (`#2166 <https://github.com/crossbario/crossbar/issues/2166>`_)
* fix: handle ``ty`` rule name differences across versions in ``check-typing`` recipe

25.12.1
-------

**Build Infrastructure Modernization (Phase 1.4)**

* new: Migrated to ``pyproject.toml`` with Hatchling build backend (removed ``setup.py``, ``setup.cfg``, ``MANIFEST.in``)
* new: Added ``uv.lock`` for reproducible dependency installations
* new: Added ``justfile`` with comprehensive task recipes (~80 recipes)
* new: Added ``.readthedocs.yaml`` for RTD v2 configuration
* new: Modernized GitHub Actions workflows (``main.yml``, ``release.yml``)
* new: Added integration tests running Autobahn examples against Crossbar.io
* new: Added smoke tests for CLI, init, and lifecycle commands
* new: Added ``docs/uvlock.rst`` documentation for uv.lock usage
* new: Expanded Python version matrix: CPython 3.11-3.14, PyPy 3.11
* new: Added ``py.typed`` marker for PEP 561 type checking support
* fix: Removed outdated workflow files (``deploy-docs.yml``, ``test-management.yml``)
* fix: Documentation restructured with Furo theme and sphinx-autoapi

21.11.1
-------

* fix: subscription forwarding (#1915)
* fix: RLink fixes (#1913)
* fix: make standalone the default personality (#1900)
* new: implement dynamic node key (#1906)
* fix: Python 3.10 compatibility issues (#1897)
* fix: add systemd-notify support to docs (#1883)
* fix: assign authid to router components to work with rlinks (#1893)
* fix: install from source (#1884)
* new: depend on Autobahn v21.11.1
* new: expand WAP web service (#1878)
* fix: various adjustments and fixes after integration of FX code base
* new: open-source code for "Crossbar.io" (~26k LOC), incl. router-to-router links
* new: changed license from AGPLv3 to [EUPLv1.2](https://eupl.eu/1.2/en) (under IP ownership of typedef int GmbH)

21.3.1
------

* fix: depend on hotfix in Autobahn for Twisted v21.2.0 (see: https://github.com/crossbario/autobahn-python/issues/1470)

21.2.1
------

* new: minimum supported Python version now is 3.7
* new: output more version infos on "crossbar(fx) version"
* fix: pin to pip v19.3.1 because of "new resolver" and confluent dependencies with conflicts
* fix: do _not_ use wsaccel on PyPy (the JIT is faster)
* fix: Docker image baking scripts and CI automation for PyPy 3

21.1.1
------

* new: callback user component function "check_config" on container/router components
* fix: support Docker images for ARM (32 bit and 64 bit)
* fix: bake Docker multi-arch images
* fix: PyPy3 CI
* new: enable autobahn client unit tests

20.12.3
-------

* fix: update and migrate CI/CD pipeline to GitHub issues
* fix: depend on Autobahn v20.12.3 - this fixes a potential security issue when enabling the Web status page (`enable_webstatus`) on WebSocket-WAMP listening transports-

20.12.2
-------

* fix: depend on Autobahn v20.12.2
* fix: CI/CD - disable MacOS CI, update Docker imaging scripts

20.12.1
-------

* new: bump dependencies
* new: CI use newer ubuntu and newer pypy
* fix: copy license file to root folder (#1825)
* fix: check for io_counters feature - macos (#1826)
* new: proxy improvements (maintain and RR multiple backend connections)
* new: function-based custom authenticators (for more authmethods)
* fix: proxy/rlink management API

20.8.1
------

* fix: "crossbar stop" subcommand crashes on Windows (#1802)
* new: use core20 for snap runtime (#1798)
* new: include node authid in generated node key file
* new: web+router+proxy worker mgmt api polish + docs
* new: refactor/cleanup IRealmContainer
* fix: management API of proxy workers
* fix: improve and polish log output of nodes

20.7.1
------

* new: various fixes and improvements to rlinks
* new: proxy worker management API
* fix: turn down log noise

20.6.2
------

* fix: management procedure "get_router_realm_links" return value not serializable (#1781)
* fix: we always have publisher/caller information (#1778)
* fix: attribute name (removed underscore)
* fix: webservice of type "path"

20.6.1
------

* new: bump CI to py 3.8
* fix: rlink fixups (#1777)
* fix: node shutdown option processing
* new: Configurable cookie headers  #issue-1511 (#1753)
* fix: fix backend closing behavior for proxy worker (#1754)
* new: proxy class authenticator 2 (#1764)
* new: add mgmt api to lookup realms by name in router workers
* fix: varies proxy worker fixes and cleanups
* fix: backend closing behavior for proxy worker

20.4.2
------

* new: proxy worker backends support wamp-cryptosign backend authentication using node key
* new: proxy workers fully support all authentication methods for frontend session
* fix: rectify proxy worker glitches and refactor proxy worker code

20.4.1
------

* new: support forwarding of options.extra to native workers
* fix: error in wamp.session.list and wamp.session.count (#1721)
* fix: ticket #1725 log on disconnect; don't bother checking before close (#1726)
* fix: close not propagated properly from backend (for websocket and rawsocket) (#1723)
* fix: handle disconnected transport during stop notification (#1716)
* new: Support Fallback Resource from packages (#1711)

20.2.1
------

* new: allow running reverse web proxy service on root path ("/")
* new: set reverse web proxy HTTP forwarding headers
* new: extend WAP web service: allow loading Jinja templates from Python package,
    check service configuration, allow running service on root path
* new: first-cut dealer timeout/cancel implementation (#1694)
* new: expand reverse WAMP proxy worker docs
* fix: depend on autobahn (and xbr) v20.2.1 and refreeze all deps
* fix: improve logging for router transport starts
* fix: remove python 2 compatibility code / remove unicode strings (#1693)
* fix: ticket #1567 mocks (#1692)
* fix: use cpy3.7 docker base images (#1690)

20.1.2
------

* fix: use time_ns/perf_counter_ns shims from txaio and remove duplicate code here
* fix: CPython 3.8 on Windows (#1682)
* new: comprehensive node configuration example / doc page

20.1.1
------

* new: OSS proxy workers refactor (#1671)
* fix: handle websocket vs rawsocket proxy clients (#1663)
* fix: use python3.8 from ubuntu archives (#1659)
* fix: snap ensurepip failure (#1658)
* new: configurable stats tracking (#1665)
* new: WAMP session statistics via WAMP meta API events (``wamp.session.on_stats``)

19.11.1
-------

* new: authrole configuration for WAP web services
* new: revise/improve WAMP proxy workers
* new: snap improvements + use py3.8
* fix: add Web-Archive service docs
* fix: remove legacy python 2 imports

19.10.1
-------

* new: router-to-router links (aka "rlinks", aka "r2r links") - enables WAMP router clustering and HA
* new: WAMP proxy workers - enables WAMP clustering and HA
* new: WAP-webservice (WAP = WAMP Application Page)
* new: Archive-webservice

19.9.1
------

* new: #1607 component restart behaviors (#1623)
* fix: bump Twisted to v19.7.0 because of CVE-2019-12855

19.7.1
------

* fix: wait for onJoin to run in start_router_component (#1613)
* fix: worker disabling from env var (#1612)
* new: load node cryptosign key on all native workers
* new: `max_message_size` for both listening and connecting transports
* fix: improve reading config values from env vars
* new: worker option `disabled` to skip starting of worker
* new: router statistics tracking and management API (`get_router_realm_stats`)

19.6.2
------

* new: WAMP meta & CB mgmt API - close router sessions by authid/authrole
* fix: turn down log noise for detaching sessions already gone
* new: allow setting authid in anonymous auth; remove setting authid/authrole from client params on anonymous auth
* fix: system/host monitor typo in stats attribute
* fix: REST bridge (#1597)
* fix: WAMP meta API guard session attribute access (#1594)
