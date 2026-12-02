---
name: reels-weekly
description: The full weekly saved-reels run - collect new saves from TikTok, Instagram, Facebook and YouTube, transcribe and summarize them plus a batch of the backlog, update the Google Sheet and weekly digest, unsave what's been processed, and push a notification to the user's phone via ntfy. Use for the scheduled Sunday run, or when the user says "run my reels digest", "do the weekly reels run", or "/reels-weekly".
---

# Weekly saved-reels run

Usually runs unattended on Sunday evening. Nobody may be watching, so:
- never sign in;
- never accept prompts or dialogs on the user's behalf;
- never click anything on the platforms except tabs, scrolling, and (in step 4 only) the save / favourite / Watch later control of items the unsave queue lists.

If something needs the user, say so in the notification and keep going with the rest.

Work from the project root (the folder that holds `reels/` and `.claude/`). The helper is `.venv/bin/python reels/bin/reels.py`. On Windows the project Python is `.venv\Scripts\python.exe` (in Git Bash: `.venv/Scripts/python`): use it wherever these steps say `.venv/bin/python`.

## Steps

0. **Silence:** run `reels.py quiet on` (mutes the computer so reels don't play out loud; the page-level mute in `reels/collectors/mute.js` also applies after every navigate).
1. **Collect:** follow `.claude/skills/reels-collect/SKILL.md` for every platform in its plan (`reels.py collections`; by default all four). Keep a list of any platform that was signed out.
2. **Process:** follow `.claude/skills/reels-process/SKILL.md`. That covers every new save, plus the backlog batch (`backlog_per_run` in `reels/config.json`, 50 by default), using subagents in batches of 8.
3. **Sync:** follow `.claude/skills/reels-sync/SKILL.md`: run `sync`, then `digest`. In this unattended run, skip the sheet setup if it isn't connected.
4. **Unsave:** follow `.claude/skills/reels-unsave/SKILL.md`. Run it only after `sync` succeeded: the unsave queue only lists items already in the sheet. Skip it if the sheet isn't connected.
5. **Notify:**
   - `reels.py notify` sends the digest headline and top picks to the user's ntfy channel. Tapping it opens the sheet.
   - If any platform was signed out, or a step failed, also send:
     `reels.py notify --error "<what needs fixing, e.g. 'Instagram signed you out: open instagram.com in the Claude browser and sign in.'>"`
   - Keep notifications to counts, creator names, categories and fixes. Never put transcripts or captions in them.
6. **Report:**
   - new saves per platform,
   - items summarized and failed,
   - items unsaved per platform,
   - backlog remaining,
   - the digest file path,
   - anything that needs the user.

## If something breaks mid-run

Don't stop the whole run for one item: `reels.py fail <id> "<reason>"` and continue.

If the helper itself is broken (for example yt-dlp errors on every item of a platform), try updating yt-dlp once:
```bash
.venv/bin/python -m pip install -q -U "yt-dlp[default]"
```
If that doesn't fix it, notify the user with `--error`.

**Always finish with** `reels.py quiet off` to restore the computer's sound, even when a step failed or you stopped early.
