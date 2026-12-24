Issue:    crossbario/crossbar#2369
Title:    [BUG] Any authenticated session can impersonate another caller or publisher through the `forward_for` option
URL:      https://github.com/crossbario/crossbar/issues/2369
State:    OPEN at freeze
Author:   @karel-un
Updated:  2026-12-24T10:35:48Z
Comments: 5
Frozen:   2026-12-24T12:54:04Z by `just new-branch`
SHA-256:  fa47b7de5da95f3930c4f37787b4df1a3c67567a38818ac82ae534060668abe3 (of everything below the line)

---

Found by Claude while we updated venv machinery for our servers. I checked it briefly, no thorough tests here. But it looks like it works. Up to you if you take it.

## Summary

Crossbar's dealer and broker take the identity they disclose to a callee (`caller`, `caller_authid`, `caller_authrole`) and to subscribers (`publisher`, `publisher_authid`, `publisher_authrole`) from the first entry of the message's
`forward_for` option whenever that option is present — without checking that the session that sent the message is a router-to-router link, the only kind of session that legitimately forwards on behalf of others. Autobahn parses `forward_for` from any peer's CALL and PUBLISH, so any authenticated session that may call a procedure can make the callee see any session ID, authid and authrole it chooses, and any
session that may publish can do the same to subscribers.

Every application that authorizes inside its procedures on the disclosed caller — the pattern caller disclosure exists for — decides for the forged identity.

## Affected versions

| Version | How established |
|---|---|
| 26.10.1 (latest release at the time of writing) | the code paths below; unit tests driving `Router.process()` with a forged CALL, PUBLISH and REGISTER fail against the release's `router.py` |
| 25.12.1 | measured end to end (below) |
| 21.3.1 | the same code paths, read in the source (`router/dealer.py` lines 982-986 there) |
| master (2026-10-23) | the same code paths, read in the source on GitHub (`dealer.py` ~1086-1100, `broker.py` ~439-444) |

Very likely every release since `forward_for` was introduced for router-to-router links.

## Root cause (crossbar 26.10.1)

- `src/crossbar/router/dealer.py`, `Dealer.processCall()`, lines 1086-1104: when the caller is disclosed and `call.forward_for` is set, `caller`, `caller_authid` and `caller_authrole` are taken from `call.forward_for[0]` — the INVOCATION carries them to the callee.
- `src/crossbar/router/broker.py`, `Broker.processPublish()`, lines 439-447: the same for `publisher`, `publisher_authid` and `publisher_authrole` of every EVENT.
- `src/crossbar/router/dealer.py`, `Dealer.processYield()`, lines 1377-1396 (`disclose = True` hard-coded): the callee named in the RESULT is taken from `yield_.forward_for[0]`.
- `dealer.py` lines 550 and 720 (REGISTER, UNREGISTER), `broker.py` lines 897 and 1122 (SUBSCRIBE, UNSUBSCRIBE): the authids in `forward_for` are excluded from the `wamp.registration.*` / `wamp.subscription.*` meta events — a client chooses who does not see its registrations.
- `dealer.py` line 1311 (CANCEL): the client's `forward_for` is extended into the INTERRUPT.
- Nothing on the way checks the sender: `Router.process()` (`src/crossbar/router/router.py` line 310) hands every message on unchanged, and autobahn accepts the option from any peer (`autobahn/wamp/message.py`, `Call.parse()` lines 6740-6741 and `Publish.parse()` lines 4287-4288 in 26.10.2).

Testaments (`wamp.session.add_testament`, whose `publish_options` are passed into a `Publish` message) reach the same broker path when the session leaves.

## Impact

Any authenticated session — the lowest-privileged account a deployment has — can:

- call any procedure it may call as any other principal: the callee sees the forged session ID, authid and authrole;
- publish (where it may publish) as any other principal;
- answer an invocation (as a callee) under another identity;
- hide its registrations and subscriptions from meta-event subscribers of its choice.

Authorization inside application components that relies on the disclosed caller is bypassed entirely. Router-level permissions are still applied to the real session's role, so the attacker needs permission to call the URI — in deployments where the router allows a role to call a procedure and the procedure itself checks the role
(the documented way to keep router configuration simple), that is exactly the case.

Measured in our product on crossbar 25.12.1 / autobahn 25.12.2: a session of the lowest role ("guest") called the user-management procedure `add_user` with `forward_for=[{"session": …, "authid": "admin", "authrole": "administrator"}]`; the procedure saw `caller_authrole == "administrator"` and created an administrator
account, with which the attacker then logged in.

Suggested severity: High — CVSS 3.1 `AV:N/AC:L/PR:L/UI:N/S:U/C:H/I:H/A:H` (8.8); the impact is that of the most powerful procedure an application gates on the disclosed caller. CWE-290 (Authentication Bypass by Spoofing), CWE-345 (Insufficient Verification of Data Authenticity).

## Reproduction

A realm with a role `user` allowed to call `com.example.` with caller disclosure:

```yaml
- name: user
  permissions:
  - uri: 'com.example.'
    match: prefix
    allow: {call: true, register: false, publish: false, subscribe: false}
    disclose: {caller: true}
```

A callee (any trusted component) registers `com.example.whoami` returning `details.caller_authrole` (registered with `RegisterOptions(details_arg="details")`). A client authenticated as role `user` calls:

```python
from autobahn.wamp.types import CallOptions

role = await session.call(
    "com.example.whoami",
    options=CallOptions(forward_for=[{"session": 1, "authid": "admin", "authrole": "admin"}]),
)
# role == "admin" — the router disclosed the forged identity
```

## Suggested fix

Honour `forward_for` only from the local leg of a router-to-router link. Our fork does it in the one place every message from a session passes through, `Router.process()`, and logs what it dropped; a router link (`RLinkLocalSession`) keeps its `forward_for`. Against 26.10.1:

```diff
--- a/src/crossbar/router/router.py
+++ b/src/crossbar/router/router.py
@@ -34,6 +34,26 @@ def _is_client_session(session):
     return hasattr(session, "_session_details")
 
 
+_RLinkLocalSession = None
+
+
+def _is_router_link(session):
+    """
+    True if ``session`` is the local leg of a router-to-router link.
+
+    Only such a session forwards messages on behalf of sessions on another router,
+    and so only its ``forward_for`` is honoured (see :meth:`Router.process`). The
+    class is imported on first use: ``crossbar.worker`` must not be loaded just
+    because this module was.
+    """
+    global _RLinkLocalSession
+    if _RLinkLocalSession is None:
+        from crossbar.worker.rlink import RLinkLocalSession
+
+        _RLinkLocalSession = RLinkLocalSession
+    return isinstance(session, _RLinkLocalSession)
+
+
 class Router(object):
     """
     Crossbar.io core router class.
@@ -314,6 +334,32 @@ class Router(object):
         if self._check_trace(session, msg):
             self.log.info(">>RX>> {msg}", msg=msg)
 
+        # A session speaks only for itself. ``forward_for`` is router-to-router
+        # metadata - the chain of sessions a message was forwarded for - and the
+        # dealer and broker take the caller / publisher / callee they disclose from
+        # its FIRST entry instead of from the session that sent the message (CALL,
+        # PUBLISH, YIELD), besides excluding its authids from meta events (REGISTER,
+        # UNREGISTER, SUBSCRIBE, UNSUBSCRIBE) and extending it (CANCEL). Honoured from
+        # any client, it lets a session name any authid and authrole as the caller of
+        # its calls, defeating every callee that authorizes on caller_authrole. So it
+        # is dropped here, the one entry point of every message a session sends -
+        # network sessions, embedded ones and testaments alike - unless the sender is
+        # a router link. A message read from FlatBuffers gets [] rather than None: it
+        # would parse its forward_for anew from the buffer on finding None.
+        forward_for = getattr(msg, "forward_for", None)
+        if forward_for and not _is_router_link(session):
+            self.log.warn(
+                "{func}: dropped forward_for {forward_for} from {msg_type} of session {session_id} "
+                "(authid={authid}, authrole={authrole}): only a router link may forward for other sessions",
+                func=hltype(self.process),
+                forward_for=forward_for,
+                msg_type=msg.__class__.__name__.upper(),
+                session_id=hlid(getattr(session, "_session_id", None)),
+                authid=hlid(getattr(session, "_authid", None)),
+                authrole=hlid(getattr(session, "_authrole", None)),
+            )
+            msg.forward_for = [] if getattr(msg, "_from_fbs", None) else None
+
         try:
             # Broker
             #
```

Tests (`src/crossbar/router/test/test_forward_for.py`, twisted.trial, through `Router.process()`): a normal call is unchanged; a forged CALL arrives with the caller's own identity; a forged PUBLISH arrives with the publisher's own identity; a forged REGISTER cannot hide from meta events; a router link's forwarded call keeps
its `forward_for` (caller from `forward_for[0]`, the link appended). The three forgery tests fail against the unpatched 26.10.1 `router.py`; `src/crossbar/router/test` (123 passed, 15 skipped) and `src/crossbar/worker/test` (23 passed, 8 skipped) pass with the change.

Rejecting the message (a protocol error) instead of dropping the option would be stricter; we chose dropping so that a client that sets the option for no reason keeps working under its own identity. Either way the decision belongs in one place.

## Hardening note: the meta API is open to every role that may call `''`

Separately, and not a bug in the narrow sense: a role granted `call` (and `subscribe`) on the prefix `''` — a common "allow everything, authorize in the components" configuration — also reaches the router's meta API. Measured on 25.12.1 with such a role:

- `wamp.session.list` / `wamp.session.get` returned every session's authid, authrole and transport details (peer address, HTTP headers);
- `wamp.session.kill_by_authrole` killed every session of another role (only the router's own `trusted` sessions are protected, `is_restricted_session()` in `router/service.py`);
- `wamp.registration.remove_callee` removed a registration of another session — in our case the dynamic authenticator's, after which every new login was refused with `no callee registered for procedure`.

The documentation could say plainly that the meta API is reachable by any role whose permissions match `wamp.`, and the example configurations that grant `''` could deny `wamp.` to non-trusted roles. (Our router configuration now does.)

## Credits

Reported by Karel Řeřicha (GHQ systems s.r.o.).

## Timeline

- 2026-10-23: found while reviewing our appliance's router configuration; measured on 25.12.1; fix in our fork, verified on 26.10.1.


---

## Comments at freeze (5)

### @oberstet, 2026-10-23T17:54:46Z

Thanks a lot for the detailed report, @karel-un!

**Confirmed** by reading current master (bd5784f7, the 26.10.1 release): the code paths are exactly as described, and nothing in crossbar or autobahn has changed them since `forward_for` was introduced. The recent `forward_for` changes were unrelated: #2080 fixed rlink bookkeeping of forwarded subscriptions and registrations, and autobahn added FlatBuffers serialization of the option (crossbario/autobahn-python#1773, crossbario/autobahn-python#1774). Neither checks who sent it.

**It goes further than application callees.** The dealer always discloses the caller for `wamp.*` and `crossbar.*` procedures (`dealer.py` ~1081), so the forged caller also reaches the router's own meta API:

- `wamp.session.add_testament` attaches the testament to `details.caller`, i.e. to the session named in `forward_for[0]` (`router/service.py` ~392). When that session leaves, the router replays its testaments through `Router.process(victim, msg)` (`router/session.py` ~1274-1278), so the broker authorizes the planted PUBLISH against the **victim's** role. A low-privileged session can thus make, for example, an admin session publish an arbitrary event on a topic only admins may publish to, once that session leaves. This is more than a misreported caller: it is a publication authorized under another session's permissions.
- `wamp.session.flush_testaments` clears the testaments of the named session in the same way.

Any role allowed to call `wamp.session.add_testament` can do this.

**The suggested fix would break rlinks in one direction.** Both legs of an rlink re-issue what they receive on "their" router, with `forward_for` set (`worker/rlink.py`, `on_event` ~148 and `on_call` ~348):

- `RLinkLocalSession` publishes and calls on the local router, where it is an embedded session, so `isinstance(session, RLinkLocalSession)` holds;
- `RLinkRemoteSession` publishes and calls on the **remote** router, where it arrives as an ordinary authenticated network session, under whatever authid and authrole the remote router assigned it.

With the check as proposed, the remote router drops `forward_for` from every message the rlink forwards to it. Callees and subscribers there would then see the rlink session instead of the original caller or publisher, and the `forward_for` chain would be cut there.

So the receiving router has to decide trust from the authenticated identity of the sending session, not from its Python class: for example, only sessions whose authrole the operator has explicitly marked as allowed to forward. Locally embedded rlink sessions could be trusted implicitly on top of that. How to express that in the configuration (a role-level flag, a permission, or a dedicated rlink role) is a design decision we'll make on this issue. Doing the check once in `Router.process()`, as you propose, looks right for where it lives.

On dropping versus rejecting: dropping keeps clients working that set the option for no reason. Rejecting makes forged attempts visible to the sender and leaves no question about which identity a message carried. We'll decide that together with the configuration question.

**On the meta API note:** this works as designed. A role granted `call` on the prefix `''` is granted `wamp.*` too, because that is what the permission says, and the router applies it to the real session's role. `is_restricted_session()` protects `trusted` sessions, and only the router's own native sessions (service agent, node controller and management, the rlink's local leg) are meant to have that authrole. While checking this, we found that the code does not enforce it: several authentication and configuration paths can give a regular session the authrole `trusted`, and no test covers any of it. That is now #2370, to be fixed the same way as below. If you know a meta procedure that lets a session do something its role's permissions do not grant, that would be a bug: please post that case.

**How we will fix it:** in three phases, each its own commit and CI run:

1. **GREEN:** first, tests that pin down the legitimate uses of `forward_for` as they work today, and pass on master:
   - normal caller and publisher disclosure without `forward_for`;
   - a call and an event forwarded over an rlink in both directions, including the remote leg arriving as a network session, with the original caller or publisher disclosed at the far end and the chain extended;
   - testaments on the session's own behalf;
   - meta events for forwarded registrations and subscriptions.

   That way the fix cannot silently break rlinks.
2. **RED:** tests for each forgery (CALL, PUBLISH, YIELD, REGISTER, UNREGISTER, SUBSCRIBE, UNSUBSCRIBE, CANCEL, and the testament path) that fail on master and show the bug.
3. **GREEN:** the fix. The phase 2 tests pass, and the phase 1 tests still pass, unchanged.

_This work is being completed with AI assistance (Claude Code)._

### @oberstet, 2026-10-23T18:04:11Z

> Found by Claude while we updated venv machinery for our servers. I checked it briefly, no thorough tests here. But it looks like it works. Up to you if you take it.

what do you mean with "looks like"? do you have a PR? and in any case, a PR needs to be GREEN-RED-GREEN TDD proven (see above).

as said: the proposed "fix" would definitely _break_ rlinks. so no, I will not take it.

but I would certainly welcome help / contributions! so if you have time and care, pls go ahead!

### @karel-un, 2026-11-09T05:22:28Z

Thanks for confirming, and for finding the testament path.

"Looks like" undersold it. The forgery was measured end to end in our product on 25.12.1 (a guest session created an administrator account). The three forgery tests in the report fail against unpatched 26.10.1 and pass with the patch, and the patched router has been running in our deployments since 2026-10-23. What I had not done was think beyond our own setup, and you found where the patch is wrong.

You are right about rlinks. We use none, which is why the class check is enough for our fork, but it is not a fix for crossbar, so we won't send it as a PR.

I reproduced the testament path today on 25.12.1, with a role user allowed to call '' and an admin session as the victim:

* wamp.session.add_testament with forward_for naming the admin session: when the admin session left, the router published on a topic only admin may publish to, disclosed as admin;
* wamp.session.flush_testaments with the same forward_for: the admin session's own testament was gone.
With our patch both stop: the testament stays on the caller's own session, and the flush clears only the caller's own testaments.

One more finding from the same test: a testament whose publish_options contain forward_for is never delivered. On replay the broker reaches assert session._session_id is not None (broker.py line 445, in 25.12.1 and 26.10.1), because the leaving session no longer has a session ID, and it ends as "Unhandled error in Deferred". I don't see a way to exploit it, but your testament tests may run into it.

On dropping versus rejecting: none of our clients sends forward_for, so either works for us.

Happy to run your branch against our setup when it's ready.

_This work is being completed with AI assistance (Claude Code)._


### @oberstet, 2026-11-09T15:09:53Z

thanks! as hinted, this will be fixed, but "GREEN-RED-GREEN TDD proven". when you say "forgery was measured end to end in our product" and "our fork is patched": where is your fork? would make sense to a look at your tests. aka "point claude" at it. I mean the one I am running which has a lot of context from my work. as I noticed you are also using claude=)

### @oberstet, 2026-12-24T10:35:48Z


Two more results from testing with two nodes connected by rlinks, on the current 26.12.1 development code. Both belong in the tests for phase 2:

- **A forged caller is also disclosed on the other node.** A call over the rlink with a forged `forward_for` reaches the callee with the forged session ID, authid and authrole, as it does on a single node.
- **An event published with `forward_for` does not cross the rlink.** The rlink takes it for an event that was already forwarded, and skips it. So once `forward_for` from clients is ignored or refused, this goes away as well.

Related: #2132, the rlink puts the caller's authrole into the `authid` of `forward_for`. It should be fixed first or together with this issue, because the tests for legitimate forwarding (phase 1) compare exactly these values.

_This work is being completed with AI assistance (Claude Code)._

