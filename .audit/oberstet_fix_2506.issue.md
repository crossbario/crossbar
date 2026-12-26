Issue:    crossbario/crossbar#2506
Title:    Update tooling pins: .cicd to wamp-cicd ba5e1f1, .ai to wamp-ai d99e872
URL:      https://github.com/crossbario/crossbar/issues/2506
State:    OPEN at freeze
Author:   @oberstet
Updated:  2026-12-26T12:48:29Z
Comments: 0
Frozen:   2026-12-26T16:42:57Z by `just new-branch`
SHA-256:  9385c343eba4d3f9cf37fa98477b9b2849dfe3b05888d7d95f1ef30d807b32ca (of everything below the line)

---

## Why

Keep the shared tooling at the current heads of wamp-cicd and wamp-ai before the 26.12.2 release.

The workflows of this repository call the shared workflows and actions of wamp-cicd with `@main`, so CI already uses the current versions of those. The pins decide what the local recipes, scripts and templates use.

## Change

- `.cicd`: `79d4c1dd` -> `ba5e1f186ce0e3222e6a07cbc0328ec094b4c2aa` (wamp-proto/wamp-cicd#96, wamp-proto/wamp-cicd#98, wamp-proto/wamp-cicd#106)
- `.ai`: `dab2b9c8` -> `d99e8724bc5426a2192486c3832a5190869118f2` (wamp-proto/wamp-ai#48 and the matching wamp-cicd pin)

Nothing else. The managed community files already match the templates of the new pin.

## Checklist

- [ ] both pins updated
- [ ] `bash .cicd/scripts/community-files.sh check .` passes
- [ ] CI passes

_Note: This issue was drafted with AI assistance (Claude Code)._


---

## Comments at freeze (0)

