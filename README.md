# Saves to Steps

By Keystone Atlas. Turns the reels you save into a weekly list of next steps in a Google Sheet.

## Quick start

1. Install the **Claude desktop app** (claude.ai/download) and sign in. You need a paid Claude plan.
2. Unzip this folder somewhere you'll keep it, for example your Documents folder.
3. In the Claude app, open the **Code** tab and choose this folder.
4. Type: **set up Saves to Steps**

Claude installs the free tools, helps you sign in to your saved lists and connect a Google Sheet, runs a test on 5 reels, and schedules the weekly Sunday run. It takes about an hour, once.

## Collections

If you sort your saves into collections, you can choose which ones it reads, and what it does with each one:
- **todos**: next steps (the standard summary);
- **content_breakdown**: the hook, format and editing style, as reference for your own content;
- **recipe**: the full recipe and ingredients.

Tell Claude, for example: "only read my Marketing and Food collections on Instagram; break down Marketing, and write out the recipes for Food." It saves that in `reels/config.json`.

## Updating

Download the latest version, then copy `.claude/`, `reels/bin/`, `reels/collectors/` and `sheets/` over your folder. Your `reels/config.json`, library and sheet are kept.

## What's inside

| Folder | What it is |
|---|---|
| `.claude/skills/` | The instructions Claude follows: setup, collect, process, sync, unsave, weekly run, catch-up, agent tasks |
| `reels/bin/reels.py` | The helper that downloads, transcribes and keeps the library |
| `reels/collectors/` | Small scripts that read your saved lists in Claude's browser |
| `sheets/apps-script.gs` | The script that writes to your Google Sheet |

Works on a Mac (fastest with an Apple chip) or a Windows PC. Everything is transcribed on your own computer.

Your saves, summaries and settings stay in this folder and your own Google Sheet. Nothing is sent to Keystone Atlas.

Questions: hello@keystoneatlas.com
