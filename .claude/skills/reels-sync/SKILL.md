---
name: reels-sync
description: Send the saved-reels library to the user's Google Sheet and write the weekly digest (Library, Actions, Content ideas, Topics and Weekly digest tabs). Use when the user says "sync my reels", "update the sheet", "write the digest", "/reels-sync", or as step 3 of reels-weekly. Also covers first-time sheet setup.
---

# Sync to the Google Sheet and write the digest

Run from the project root:

```bash
.venv/bin/python reels/bin/reels.py sync     # new and changed items -> sheet
.venv/bin/python reels/bin/reels.py digest   # this week's digest -> reels/digests/<date>.md and the sheet's Weekly digest tab
```

On Windows the project Python is `.venv\Scripts\python.exe` (in Git Bash: `.venv/Scripts/python`): use it wherever these steps say `.venv/bin/python`.

- `sync` only sends items whose sheet row would change, so it's cheap to run often.
- `digest` covers items summarized in the last 7 days. Its `headline` and `picks` go into the phone notification.
- If `sheet_url` in `reels/config.json` is empty, `sync` fails with "No Google Sheet connected yet". In that case:
  - Run `digest --no-sheet` so the digest file is still written.
  - Tell the user the sheet isn't connected, and offer the setup below. In an unattended run, skip both and just report it.

## First-time sheet setup (needs the user)

1. Create the spreadsheet with the Google Drive connector: `create_file` with title "Saved Reels" and content mime type `application/vnd.google-apps.spreadsheet`. Give the user its link.
2. Put this install's script on the clipboard:
   ```bash
   .venv/bin/python reels/bin/reels.py script --copy
   ```
   This works on Mac (pbcopy), Windows (clip) and Linux. If it answers `"copied": false`, it wrote the script to the `file` it names instead: tell the user to open that file, copy everything, and delete the file after pasting. The script contains the secret from `reels/config.json`. Don't print it into the chat.
3. The user does these steps themselves:
   - In the sheet, open **Extensions → Apps Script**, select all, paste, and Save.
   - **Deploy → New deployment**, type **Web app**, *Execute as* **Me**, *Who has access* **Anyone**, then **Deploy**.
   - Approve the permissions. If Google shows "unverified app", click **Advanced → Go to …**, because it's the user's own script.
   - Copy the **Web app URL** and paste it back to you.
4. Save that URL as `sheet_url` in `reels/config.json`, keeping the other keys. Then run `sync`; the first sync creates the tabs. Then run `digest`.

**If the script changes later:** run the `script --copy` step again. The user pastes over the old code, then uses **Deploy → Manage deployments → Edit (pencil) → Version: New version → Deploy**, so the URL stays the same.
