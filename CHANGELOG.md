# Changelog

Versions apply to both the Claude Code plugin and the browser extension. Raise `version` in `plugins/token-steward/.claude-plugin/plugin.json`, `extension/manifest.json` and `plugins/token-steward/scripts/steward/__init__.py` together for every release; installed copies only update when it changes. A test checks the three agree.

## 1.6.2
- Extension: reads the effort level shown inside claude.ai's model button ("Opus 5.5 Extra"), and understands claude.ai's "Extra" level (the API's xhigh).

## 1.6.1
- Claude Code: `/token-steward:tips-every-time` and `/token-steward:tips-spaced` let a person see every tip, without spacing, per-session caps or back-off (admins can remove the option with `nudge.allow_every_tip`). The extension already had this switch.

## 1.6.0
- `/token-steward:doctor`: a self-check for people and IT support (Python, data folder, firm config, status line, recorded usage).
- `/token-steward:forget-my-data`: deletes all of a person's Token Steward data on that machine.
- `retention_days` (default 365): older archived history is deleted automatically.
- An invalid pattern in a firm's config is skipped and reported by the doctor, instead of switching off every tip.
- Reports no longer crash on Windows consoles that use a legacy code page.
- Zero cost reads "$0.00" instead of "<$0.01".
- Continuous integration on Linux, macOS and Windows, Python 3.8 and 3.12; licence, privacy statement and this changelog.

## 1.5.6
- Extension: "Show a tip every time" switch in the toolbar window (admins can remove it with `allowEveryTip`).

## 1.5.5
- Extension: tips for text already in the message box, tips kept on screen, "Check this page" diagnostics.

## 1.5.4
- Reports ignore old entries left by Token Steward's own commands.

## 1.5.3
- Token counts split into cached context, new input and output.

## 1.5.2
- Token Steward's own commands are no longer measured or thanked.

## 1.5.1
- Hooks and commands work in Windows PowerShell 5.1 (no `||`, `&&` or redirection; exec-form hooks).

## 1.5.0
- Named-task tips in both directions (26 consulting and engineering tasks).
- Reports show approximate cost, the most expensive task, a by-task table, and an optional firm percentile from a published benchmark.

## 1.4.x
- Tokens and plan limits instead of dollars by default; status line for session and weekly limits.
- A task counts as right-sized only when at least 1.5× lighter than the reference.

## 1.0.0
- First release: tips, thank-yous, savings dashboard, browser extension.
