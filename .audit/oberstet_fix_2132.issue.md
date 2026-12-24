Issue:    crossbario/crossbar#2132
Title:    RLink forward details authid contains authrole
URL:      https://github.com/crossbario/crossbar/issues/2132
State:    OPEN at freeze
Author:   @DZabavchik
Updated:  2026-12-24T10:35:40Z
Comments: 1
Frozen:   2026-12-24T11:22:12Z by `just new-branch`
SHA-256:  537b87093f291edf15decfbd26e71bc04f0fd11ab3e0f769e9f7dadd414b00a1 (of everything below the line)

---

There are just multiple instances of the same typo in RLink.  Which is preventing loop detection when forwarding from working correctly.

```            this_forward = {
                'session': details.caller,
                'authid': details.caller_authrole,    <===== 
```

---

## Comments at freeze (1)

### @oberstet, 2026-12-24T10:35:40Z


Confirmed on the current 26.12.1 development code, with two nodes connected by rlinks. The callee sees this for a call from the other node:

| | authid | authrole |
|---|---|---|
| the caller's session | `5F3C-FTFC-TSKV-XKUW-LWW6-C6JU` | `anonymous` |
| disclosed to the callee | `anonymous` | `anonymous` |

So besides loop detection, it affects every procedure that uses `details.caller_authid`: over an rlink, all callers with the same role look like the same user. Forwarded events are not affected, there the publisher's authid is correct.

In current code it is one place, `on_call()` in `src/crossbar/worker/rlink.py`. The fix comes with a two-node test which compares the disclosed session ID, authid and authrole with those of the real caller, in both directions.

_This work is being completed with AI assistance (Claude Code)._

