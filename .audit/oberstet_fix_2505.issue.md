Issue:    crossbario/crossbar#2505
Title:    Static authorization: define when a pattern-based subscription or registration is allowed
URL:      https://github.com/crossbario/crossbar/issues/2505
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-26T12:48:18Z
Comments: 0
Frozen:   2026-12-26T20:01:15Z by `just new-branch`
SHA-256:  afaed6960f764dc805a2ec8fc91f882b931f0c684e72507b88f1868928575527 (of everything below the line)

---

## Background

With #2499, it is precisely defined which permission rule applies to a URI. This is still missing for pattern-based subscriptions and registrations (`"match": "prefix"` or `"wildcard"`), which are about many URIs, and thus possibly about several rules.

## Definition

A pattern is allowed if, and only if, the action is allowed for every URI the pattern matches, using the rules of #2499. When in doubt, it is denied.

## Tasks

- [ ] implement this for static authorization
- [ ] take the matching policy into account when authorizations are cached
- [ ] name the rule in the log of the router worker when a pattern is denied
- [ ] documentation, including what a dynamic authorizer gets for a pattern
- [ ] tests

## Compatibility

Clients which subscribe or register with a broad pattern may be denied after the update, depending on the rules of their role. This needs a note in the changelog.

_Note: This issue was drafted with AI assistance (Claude Code)._


---

## Comments at freeze (0)

