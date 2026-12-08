# Token Steward: privacy and data handling

For security reviews, works councils and the Chrome Web Store listing. It covers the Claude Code plugin and the claude.ai browser extension.

## Summary

- **No prompt or response text is ever stored or sent**, by the plugin or the extension.
- **Everything stays on the person's own machine** unless the firm turns on the optional telemetry endpoint.
- **People can delete their own data** at any time with `/token-steward:forget-my-data`, or in the browser by removing the extension.

## What is stored, and where

| Data | Plugin (Claude Code, Cowork) | Extension (claude.ai) |
|---|---|---|
| Per task: time, model, effort, task category (e.g. "routine"), named task id (e.g. `email-polish`), token counts, estimated cost and reference cost, whether a tip was shown or acted on, and the session and weekly limit percentages at the time | `ledger.jsonl` in Claude Code's plugin data folder (`~/.claude/plugins/data/token-steward-*/`) | Browser extension storage, last 2,000 replies |
| Running totals and tip counters | `totals.json`, same folder | Browser extension storage |
| Per-session working state (prompt counts, last model and effort) | `sessions/*.json`, same folder, deleted after 30 days | In memory only |
| Session and weekly limit percentages from Claude Code's status line | `~/.claude/token-steward/limits.json`, overwritten each update | Not available |
| Preferences (snooze, "show a tip every time") | `prefs.json` | Browser extension storage |
| A one-way hash of a prompt, only in `confirm` mode, so a re-sent prompt is let through | Session state, at most 20, deleted with the session | Not used |

Nothing in this table contains what someone typed or what Claude answered.

## Retention

- **Plugin:** archived history files older than `retention_days` (default 365) are deleted automatically. Session state is deleted after 30 days.
- **Extension:** keeps the most recent 2,000 replies.

## Network

| Connection | When | What is sent |
|---|---|---|
| None | Default | Nothing |
| Firm telemetry endpoint (`telemetry.endpoint`) | Only if the firm sets it | One record per completed task with the fields in the table above. The session id is hashed. A person identifier (a hash of username and machine) is included only if `telemetry.include_user_id` is on. No text. |
| Firm benchmark file (`benchmarks.source`) | Only if the firm sets it | Nothing is sent. The file is downloaded at most once a day. |

The extension makes no network requests at all.

## Permissions

- **Plugin:** runs local hooks when sessions start, when a prompt is submitted and when Claude stops. The status line setup writes one `statusLine` entry into the person's own Claude Code settings, and never replaces an existing one.
- **Extension:** `storage` only, and it runs only on `https://claude.ai/*`. It reads what is on the claude.ai page (the message being typed, the model menu, reply lengths) to give tips, and stores only the fields above.

## Deleting data

- **Plugin:** `/token-steward:forget-my-data` deletes the history, totals, preferences, session state and limits snapshot on that machine. Uninstalling the plugin also deletes its data folder.
- **Extension:** removing it from the browser deletes its storage.
