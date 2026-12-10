# Token Steward Live

A companion to the Token Steward plugin for Claude Code (terminal, desktop Code tab, VS Code).

- **Tips while you type.** As you write a message, a coloured row appears above the prompt box when your model or effort looks heavier (amber) or lighter (blue) than the task needs, with the `/model` or `/effort` command to switch. Press **Dismiss** to hide it until you send. Nothing is blocked; just send to ignore it.
- **Notices in colour.** Token Steward's own notices (tips after sending, thank-yous, milestones) are drawn in a coloured box with a bold title instead of plain grey text.

It reads your draft only on your machine to pick a tip; nothing is stored or sent anywhere.

It does not work in claude.ai chat, which doesn't run Claude Code plugins: use the Token Steward browser extension there.

## Install

```
/plugin install token-steward-live@ai-stewardship
```

Install it next to `token-steward` (which measures usage and powers the reports).

## Rules

`hooks/rules.ts` is generated from `plugins/token-steward/config/defaults.json`. After changing the defaults, run:

```
python3 tools/build_live_rules.py
```

Tests: `claude plugin test plugins/token-steward-live`.
