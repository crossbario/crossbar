Issue:    crossbario/crossbar#2499
Title:    Static wildcard permission matcher: overlapping rules can shadow an explicit deny (GHSA-8656)
URL:      https://github.com/crossbario/crossbar/issues/2499
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-26T09:09:49Z
Comments: 0
Frozen:   2026-12-26T09:45:25Z by `just new-branch`
SHA-256:  728e92300068ef763aa7f9144dc8aca921ddbddd633cfc49b7c32a99ed3faf91 (of everything below the line)

---

## Summary

In a static role, two wildcard permission rules that share the same fixed part before the first `..` collide, and only the last one listed is used. As a result a later wildcard rule can shadow an earlier, explicit **deny**, and a call that should be denied is allowed. This is the behaviour already noted for 26.11.1/26.12.1 (GHSA-8656-j22x-xh28, see #2444); this issue tracks the actual fix.

## Root cause

In `RouterRoleStaticAuth.__init__` (`src/crossbar/router/role.py`) each wildcard rule is stored under the trie key `perms.uri[:perms.uri.index("..")]`, so all wildcard rules sharing a fixed prefix map to one key and the last one listed overwrites the others:

```python
if ".." in perms.uri:
    trunc = perms.uri[: perms.uri.index("..")]
    self._wild_permissions[trunc] = perms          # collision: last writer wins
```

`authorize()` then consults only a single surviving rule via one `longest_prefix_value()` lookup, so it never considers the other rules that also match the URI. The same single-lookup weakness exists on the exact/prefix trie.

## Behaviour matrix (confirmed by calling `RouterRoleStaticAuth.authorize()` directly)

| | Rules (in order) | Call | `allow` | Correct? |
|---|---|---|---|---|
| A | allow prefix `com.`; deny wildcard `com..private` | `com.foo.private` | False | yes |
| B | A + allow wildcard `com..public` | `com.foo.private` | **True** | no — deny shadowed |
| C | allow prefix `com.`(deny); allow `com..public`; deny `com..private` | `com.foo.public` | False | no — allow lost (fails closed) |
| D | A + allow wildcard `com.foo..status` | `com.foo.private` | **True** | no — *different* prefix key, still bypassed |
| E | deny prefix `com.`; allow exact `com.foo`; default allow | `com.foo.bar` | **True** | no (only when default allows) |
| F | deny exact `com.foo`; allow prefix `com.foo` | `com.foo` | **True** | no — exact/prefix collision |

Case **D** matters for the fix: there is no key collision there, yet the bypass still happens because `authorize()` takes only the single longest-prefix wildcard and gives up. A fix that merely "keeps all rules sharing a prefix key" closes B but not D.

## Fix direction

The matcher must consider **all** rules that match a URI and apply one documented precedence, instead of two independent longest-prefix lookups:

- exact beats wildcard beats prefix;
- among wildcards, the most specific pattern wins, with deterministic tie-breaking;
- a deny at the winning specificity wins over an allow at the same specificity (fail closed).

As a defensive interim, config validation can reject a rule set whose wildcard/prefix keys collide, rather than silently dropping rules.

## Acceptance criteria

- [ ] All matching rules are considered; no rule is silently dropped on insertion.
- [ ] Cases A–F above resolve correctly, in **both** rule-insertion orders.
- [ ] Unit tests for A–F (both orders) calling `authorize()` directly.
- [ ] Documentation of the precedence policy in the authorization docs.
- [ ] (Interim, optional) the config validator flags colliding wildcard/prefix keys.

## References

- GHSA-8656-j22x-xh28 (Medium, CWE-863); deferred note in the 26.11.1 and 26.12.1 changelog (#2444)
- Wildcard matcher introduced in #1092 (`a26ea56b`, 2017), so every release supporting `match: "wildcard"` is affected

---

_Note: This issue was drafted with AI assistance (Claude Code)._


---

## Comments at freeze (0)

