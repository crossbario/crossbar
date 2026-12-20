# AGENTS.md

Read [CONTRIBUTING.md](CONTRIBUTING.md), [DEVELOPMENT.md](DEVELOPMENT.md), and [AI_POLICY.md](AI_POLICY.md) before making changes or opening a pull request.

- **Uninitialized `.ai` submodule:** `AI_POLICY.md` and `CLAUDE.md` are symlinks into the `.ai` submodule (`wamp-proto/wamp-ai`); if `.ai/` is empty, initialize submodules or read those files from `wamp-proto/wamp-ai`.
- **AI-assistance disclosure:** Every pull request requires `.audit/<github-username>_<branch>.md` (use an underscore, never `:` or `/`); the exact template is in [CONTRIBUTING.md](CONTRIBUTING.md#ai-assistance-disclosure).
- **Commit attribution:** Do not add `Co-authored-by` or other AI-attribution trailers to commits, per `AI_POLICY.md`.
- **Issue-first and test-driven PRs:** Follow the issue-first workflow, red/green CI steps, and checklist in [CONTRIBUTING.md](CONTRIBUTING.md) and `.github/pull_request_template.md`.
