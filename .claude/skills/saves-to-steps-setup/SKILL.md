---
name: saves-to-steps-setup
description: First-time setup of Saves to Steps (by Keystone Atlas) on a Mac or Windows PC - install the free tools into this folder, connect the user's saved lists and a Google Sheet, run a 5-reel test, and schedule the weekly Sunday run. Use when the user says "set up Saves to Steps", "install this", "get started" or "/saves-to-steps-setup", or when reels/config.json is missing.
---

# Set up Saves to Steps

You are setting this up for someone who may not be technical. Do the work yourself, explain each step in one plain sentence, and only ask them for things only they can do (sign in, pick an option, approve a prompt). Never type their passwords, never sign in for them, never buy anything.

Work from the project root (the folder that holds `reels/` and `.claude/`). Keep everything inside this folder unless a step below says otherwise.

## 1. Check the computer

- Find the operating system (`uname -s` on Mac; on Windows, PowerShell `$PSVersionTable` or `ver`).
- **Mac:** note whether it has an Apple chip (`uname -m` gives `arm64`). Apple chips use `requirements-mac.txt`. An Intel Mac uses `requirements-windows.txt` minus `pycaw` and `comtypes`.
- **Windows:** use `requirements-windows.txt`. Wherever the skills say `.venv/bin/python`, use `.venv\Scripts\python` instead.
- Tell the user which one you found and that the rest takes about 20 minutes, mostly waiting.

## 2. Install the free tools

1. **Python 3.11 or newer.** Check with `python3 --version` (Mac) or `py --version` (Windows).
   - Missing on Mac: ask the user to install it from python.org (the big yellow Download button), or run `brew install python@3.12` if they already use Homebrew.
   - Missing on Windows: run `winget install -e --id Python.Python.3.12` (Windows will ask them to approve it).
2. **ffmpeg** (reads the audio from videos).
   - Mac: if `ffmpeg -version` fails, download the static build from https://evermeet.cx/ffmpeg/ into `~/.local/bin/` and make it executable, or `brew install ffmpeg` if they use Homebrew.
   - Windows: `winget install -e --id Gyan.FFmpeg`, then open a new terminal so it's on PATH.
3. **The project's Python environment:**
   - Mac: `python3 -m venv .venv && .venv/bin/python -m pip install -U pip && .venv/bin/python -m pip install -r requirements-mac.txt`
   - Windows: `py -m venv .venv; .venv\Scripts\python -m pip install -U pip; .venv\Scripts\python -m pip install -r requirements-windows.txt`
4. Copy `reels/config.example.json` to `reels/config.json` if it isn't there yet.
5. Check it works: `.venv/bin/python reels/bin/reels.py status` should print counts of zero.

## 3. Ask about them (once)

Ask in one short message:
- their TikTok username and Instagram username (without the @), or "skip" for platforms they don't use;
- in one sentence, what they do (for example "I run a café and post on Instagram"). This goes in `about_me` so the summaries suggest next steps that fit their business.

- optional: do they sort saves into collections (for example Food, Marketing, Client work)? If yes, which ones should it read, and what should it do with each:
  - `todos`: next steps (the standard summary);
  - `content_breakdown`: hook, format and editing style, as reference for their own content;
  - `recipe`: the full recipe and ingredients.
  Also ask: should it read only those collections and ignore everything else?

Save the answers in `reels/config.json`. For collections, use the exact collection names as they appear on the platform:
```json
"only_listed_collections": true,
"platforms": ["instagram", "facebook"],
"collections": [
  {"platform": "instagram", "name": "Marketing", "mode": "content_breakdown"},
  {"platform": "instagram", "name": "Food", "mode": "recipe"},
  {"platform": "facebook", "name": "Business tips", "mode": "todos"}
]
```
`platforms` lists the platforms to read at all. With collections, set `"unsave_after_processing": false` unless they want processed reels taken out of their collections.

## 4. Sign in to the saved lists

The collectors read the saved lists in Claude's **built-in browser** (the browser pane in the Claude desktop app).
- Open tiktok.com, instagram.com, facebook.com and youtube.com there, one at a time, and ask the user to sign in themselves. Wait for "done" before the next one.
- Skip any platform they said they don't use.

## 5. Connect the Google Sheet

Follow `.claude/skills/reels-sync/SKILL.md`, section "If `sheet_url` is empty". It needs the Google Drive connector turned on in Claude; if it isn't, tell the user where to turn it on (Settings, then Connectors) and wait.
The user has to paste the script and click Deploy themselves in Google. Walk them through it one click at a time.

**Optional extras** (ask once, skip if they're not interested):
- **Phone notification each Sunday:** install the free ntfy app, pick a long random topic name, save it as `ntfy_topic`.
- **Agent tasks:** create a "Reel Research" folder in their Google Drive with the connector and save its id as `research_folder_id`. Explain that nothing runs until they tick Approve in the sheet's Agent tasks tab.

## 6. Test with 5 reels

Run a small version of `.claude/skills/reels-weekly/SKILL.md`: collect, then process only 5 items (`backlog_per_run` stays as set; pass `--limit 5` to `pending`), sync and digest. Skip the unsave step on this first run. Show the user the sheet link and one example summary.

On a Windows PC without a gaming graphics card, transcribing takes 1–3 minutes per reel. That's normal.

## 7. Schedule the weekly run

Create a scheduled task in the Claude desktop app for **Sunday 7pm** that runs `/reels-weekly` in this folder. If they have a big backlog, offer a daily `/reels-catchup` as well (it stops itself when the backlog is empty).

## 8. Finish

Tell them, in three lines: what runs and when, where the sheet is, and that they can say "run my reels digest" any time. Questions go to hello@keystoneatlas.com.
