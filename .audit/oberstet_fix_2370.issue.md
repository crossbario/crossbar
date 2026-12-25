Issue:    crossbario/crossbar#2370
Title:    Only the router's own sessions may have authrole "trusted" — enforce it and test it
URL:      https://github.com/crossbario/crossbar/issues/2370
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-10-23T17:55:54Z
Comments: 0
Frozen:   2026-12-25T09:09:44Z by `just new-branch`
SHA-256:  b9d1c28f8b18f25a879d5ff3eb4de6430c88fd164952a1fda6f9d550eace9085 (of everything below the line)

---

**Intended:** the authrole `trusted` belongs only to the router's own native sessions: the realm service agent, the node controller, the management session, and the local leg of an rlink. A regular session never gets it, however it joins: anonymous or authenticated, over any transport, or embedded in a router or container worker. A `trusted` session is authorized for everything (`RouterTrustedRole.authorize()` returns `True`, `router/role.py:214`), always has its caller disclosed (`router/router.py:478`), and is protected from the meta API's kill procedures (`is_restricted_session()`, `router/service.py:28`).

**Actual (master bd5784f7, by reading the code):** only one place enforces this. `Router.add_role()` refuses to define a role named `trusted` (`RESERVED_ROLES`, `router/router.py:44` and `:392`). Several paths still let a regular session end up with authrole `trusted`:

| Path | Where | Who chooses the role |
|---|---|---|
| Static auth config: a principal's `role`, anonymous `role`, or `default-role` set to `"trusted"` | `router/auth/pending.py:127-129` | the operator's config |
| A dynamic authenticator returning `{"role": "trusted"}` or just `"trusted"` | `router/auth/pending.py:113-127` | application code (the authenticator) |
| `anonymous-proxy` | `router/auth/anonymous.py:118-140` | the client, via `proxy_authrole` in its HELLO `authextra` |
| `cryptosign-proxy` | `router/auth/cryptosign.py:539-562` | the client, after a successful cryptosign check |
| An embedded router component with `"role": "trusted"` | `common/checkconfig.py` ~3166, `worker/router.py:913` | the operator's config |

- **Why the auth paths succeed:** the final role check in `PendingAuth._assign_principal()` explicitly lets `trusted` through, although no realm defines it as a role (`router/auth/pending.py:154`: `if self._authrole not in ["trusted", "anonymous"] and not ...has_role(...)`).
- **Embedded components:** `checkconfig` accepts any role string, with the comment "trusted setup anyways", and `RouterSessionFactory.add()` (`router/session.py:1384`) does not check the role.
- **`anonymous-proxy`:** nothing limits it to Unix domain sockets. The master node's arealm uses it only over UDS on localhost (`master/arealm/arealm.py:687`), but that is convention. A TCP transport that offers it lets any client join as `trusted` by asking for it.

**Coverage:** no test covers `RESERVED_ROLES`, `is_restricted_session()`, `anonymous-proxy` or `cryptosign-proxy`.

Found while analysing #2369, where the forged-caller path also reaches the router's meta API.

## Plan: GREEN-RED-GREEN

Each phase is its own commit and CI run.

1. **GREEN:** tests for what must keep working, passing on master:
   - the native sessions (realm service agent, node controller, node management, the rlink's local leg) join as `trusted` and can use the meta API;
   - `Router.add_role()` refuses a role named `trusted`;
   - `is_restricted_session()` protects `trusted` sessions from `wamp.session.kill`, `kill_by_authid` and `kill_by_authrole`;
   - a regular session with an ordinary role is authorized by that role's permissions.
2. **RED:** one test per path in the table above, each showing that on master a regular session ends up as `trusted`.
3. **GREEN:** the fix:
   - authentication rejects an assigned authrole `trusted` (static config, dynamic authenticator, both proxy methods);
   - config checking rejects `"role": "trusted"` for embedded components and in transport auth config;
   - the phase 1 tests still pass, unchanged.

**Decisions to make before phase 3:**
- **Proxy methods:** the proxy forwards the frontend session's identity, which is never `trusted` once the auth paths reject it. Should `anonymous-proxy` and `cryptosign-proxy` refuse `trusted` outright?
- **UDS only:** should `anonymous-proxy` be allowed on Unix domain socket transports only?
- **Embedded components:** is there a supported use for one as `trusted`? If so, it needs its own explicit, documented option, not the general `role` field.

_This work is being completed with AI assistance (Claude Code)._


---

## Comments at freeze (0)

