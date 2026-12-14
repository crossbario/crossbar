Issue:    crossbario/crossbar#2429
Title:    Make zlmdb/cfxdb/numpy optional (crossbar[db] extra) so the community router runs on PyPy 3.12
URL:      https://github.com/crossbario/crossbar/issues/2429
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-08T19:30:12Z
Comments: 0
Frozen:   2026-12-08T19:30:49Z by `just new-branch`
SHA-256:  f453a7ef4bc55ad857396e406402b90d9c45b4e8e890f95273b1b4d14e0b0909 (of everything below the line)

---


## Motivation

Crossbar's PyPy support is a top-priority MUST (see AI_GUIDELINES / CLAUDE.md).
Today it is blocked on PyPy 3.12 by a hard, unavoidable dependency chain, and the
block is **upstream and not resolvable by any Python-floor choice**:

- **numpy** will not ship PyPy wheels: numpy/numpy#33613 was closed *not planned* —
  *"PyPy is not a supported tier 2 platform and will not get wheels on PyPI"*
  (PyPy 3.12 broke randomgen, numpy/numpy#33281; deemed not mature for tier-2).
  The only forward hope is a conditional *maybe* PyPy 3.13 in numpy 2.7.
- numpy's last PyPy wheels are `pp311` (PyPy 3.11, numpy 2.4.6); **cryptography**
  (crossbar's security-critical dep, via autobahn) ships PyPy wheels only for
  `pp312` and has **dropped `pp311`**. The two are **disjoint** — there is no
  PyPy version with binary wheels for *both* numpy and cryptography, at any
  Python floor. So a package needing both (crossbar does, via cfxdb) has no
  viable PyPy target until the ecosystem re-converges (realistically PyPy 3.13 +
  numpy 2.7 + a cryptography that ships `pp313`, ~mid-to-late 2027, conditional).

Rather than block *all* of crossbar on that, this issue makes the numpy-dependent
features **optional** so the **community / standalone WAMP router runs on PyPy
3.12 now**, with the persistence and Fabric/XBR tiers available on CPython and
re-enabled for PyPy at the 2027 convergence.

Companion work this builds on: zlmdb makes numpy optional (crossbario/zlmdb#224);
cfxdb declares numpy explicitly and keeps requiring it (crossbario/cfxdb#161);
PyPy 3.12 re-enable tracked in crossbario/zlmdb#223 and
crossbario/autobahn-crossbar-fleet#37.

## Background — the dependency topology (verified)

crossbar's use of zlmdb/cfxdb/numpy stratifies into three clean tiers:

| Tier | Needs the stack? | Feature |
|---|---|---|
| **Community / standalone router** | No (at runtime) | WAMP routing, auth, WebSocket/RawSocket, **memory/file cookie store**, **in-memory event history + call queue** (`RealmStoreMemory`) |
| **Config-gated persistence** (community personality) | Yes | DB-backed cookie store (`cookie.store.type: database`); **cfxdb realm store** = persistent event history + persistent call queue (`store.type: cfxdb`) |
| **edge / master / network personalities** | Yes (hard) | XBR market maker (edge); CFC management realm + clustering + usage metering (master); XBR network node (network) |

Key facts:

- **crossbar's own direct numpy use is `np.datetime64`/`timedelta64` only — zero
  array math.** It exists solely because cfxdb/zlmdb model schemas type
  timestamps as `datetime64`. So once zlmdb/cfxdb are off the community path,
  numpy falls away automatically (community constructs no `datetime64`).
- **The single coupling to the community path is `src/crossbar/router/cookiestore.py`**:
  it does top-level `import numpy` (16), `import zlmdb` (18) and
  `from cfxdb import cookiestore` (26), and the core transport
  `src/crossbar/router/protocol.py` imports it unconditionally — so *every*
  router worker eagerly imports the whole stack today. The only runtime numpy use
  there is line 543 (`cookie.created = np.datetime64(time_ns(), "ns")`), inside
  `CookieStoreDatabaseBacked` (448). `CookieStoreMemoryBacked` (170) and
  `CookieStoreFileBacked` (290) never touch it. `router/realmstore.py`
  (`RealmStoreMemory`) is numpy-free. `import crossbar` and `crossbar version`
  already tolerate a missing stack (lazy / `try/except ImportError`).
- Personalities already select stores at runtime: community
  `REALM_STORES = {"memory": RealmStoreMemory}` (`personality.py:299`); edge adds
  `{"cfxdb": RealmStoreDatabase}` (`edge/personality.py:410`); the store is built
  only when a realm config has a `store` block (`router/router.py:717`); the
  cookie-store type is chosen at `router/protocol.py:523-538`.

So the refactor surface is small: the linchpin is the cookiestore import.

## Scope — Phase 1

1. **Dependencies**: move `zlmdb`, `cfxdb`, `numpy` out of `[project].dependencies`
   (currently `zlmdb>=26.11.1` :53, `cfxdb>=26.11.1` :54, `numpy>=1.24.1` :117)
   into a new extra, e.g.:
   ```toml
   [project.optional-dependencies]
   db = ["zlmdb[numpy]>=<next>", "cfxdb>=<next>", "numpy>=1.24.1"]
   ```
   (cfxdb transitively carries web3/eth-* for XBR.) Base `dependencies` keeps
   `autobahn[all]` and the rest. `pip install crossbar[db]` reproduces today's
   full install.
2. **Lazy cookiestore imports**: move `import zlmdb` / `from cfxdb import
   cookiestore` / `import numpy` in `router/cookiestore.py` out of module
   top-level and into `CookieStoreDatabaseBacked` (the memory/file backends need
   none of them). This frees the core router transport from the stack.
3. **Fail loud, not at import**: when a node config selects a DB-backed cookie
   store, a `cfxdb` realm store, or an edge/master/network personality while
   `crossbar[db]` is not installed, raise a clear, actionable error
   (`install crossbar[db]`), mirroring zlmdb#224's `NumpyRequiredForThisFeature`.
   No silent fallback.
4. **Python floor + matrix**: bump `requires-python` to `>=3.12` (fleet floor,
   crossbario/autobahn-crossbar-fleet#37) and add **PyPy 3.12 to the base /
   community** test + wheel matrix. The `[db]` / edge / master / network test
   legs stay **CPython-only** (numpy blocks PyPy there).

## Result — what runs on PyPy 3.12 vs. deferred to CPython

**Runs on PyPy 3.12 (base `pip install crossbar`):** full standalone / community
WAMP router — routing, authentication, WebSocket/RawSocket, **file-backed cookie
persistence** (survives restarts, no DB), **in-memory event history + call
queue**.

**Deferred to CPython until the ~2027 convergence (install `crossbar[db]`):**
LMDB-persistent cookie store; **persistent** (cross-restart) event history + call
queue; edge XBR market maker; master CFC management realm / clustering / usage
metering; network XBR node.

## Non-goals / boundary

- **Event history + call queue and the XBR/master/network features stay on the
  numpy zlmdb ORM.** Their `datetime64` is load-bearing in the storage **keys**
  (`cfxdb/realmstore/_event.py:171 Events(MapOidTimestampFlatBuffers)`,
  `_session.py:678 IndexSessionsBySessionId(MapUint64TimestampUuid)` — time-ordered
  range-scan keys baked into the on-disk encoding). De-numpy-ing them would change
  key types, disk format and scan logic = high risk, not worth it.
- **Phase 2 (separate, "very maybe"):** a *numpy-free* persistent LMDB cookie
  store. Feasible at the storage layer (the cfxdb cookie store already uses the
  numpy-free `MapUuidFlatBuffers` + `MapStringUuid`, FlatBuffers int64-ns on disk;
  numpy is only at 3 property boundaries in `cfxdb/cookiestore/_cookie.py`), but
  the schema lives in numpy-requiring cfxdb, so it would need re-homing to a
  numpy-free module — and the file-backed store already gives numpy-free
  cross-restart persistence, so the marginal value is small. To be proven worth
  it before doing; **not part of Phase 1.**

## Compatibility / migration

This changes install behavior: a plain `pip install crossbar` no longer pulls
zlmdb/cfxdb/numpy, so persistence and the edge/master/network personalities need
`pip install crossbar[db]`. Document prominently in the changelog and
install/upgrade docs. No on-disk format change; no WAMP protocol change.

## Testing

- Base install (no `[db]`) on **PyPy 3.12** and CPython: a standalone router
  starts, routes WAMP, serves WebSocket, uses memory/file cookie stores and
  in-memory event history + call queue — all with numpy/cfxdb/zlmdb absent.
- `crossbar[db]` install (CPython): existing persistence + edge/master/network
  suites pass unchanged.
- Fail-loud: configuring a DB cookie store / `cfxdb` realm store / edge-master-
  network personality **without** `[db]` raises the clear install error (not a
  bare `ImportError` at import time, and not a silent degrade).
- `import crossbar` and `crossbar version` succeed with the stack absent
  (regression guard for the lazy/guarded paths).

## Acceptance criteria

- `pip install crossbar` on PyPy 3.12 yields a working standalone router (the
  feature set above), with numpy/cfxdb/zlmdb not installed.
- `pip install crossbar[db]` reproduces today's full feature set on CPython.
- `requires-python >=3.12`; base/community CI + wheels include PyPy 3.12; `[db]`
  and personality legs are CPython-only and green.
- Clear migration note shipped.

## References

- crossbario/zlmdb#224 (zlmdb numpy optional), crossbario/cfxdb#161 (cfxdb
  explicit numpy), crossbario/zlmdb#223 (PyPy 3.12 re-enable),
  crossbario/autobahn-crossbar-fleet#37 (fleet propagation).
- numpy/numpy#33613 (PyPy wheels not planned), numpy/numpy#33281 (randomgen /
  tier-2 maturity).

---

## Comments at freeze (0)

