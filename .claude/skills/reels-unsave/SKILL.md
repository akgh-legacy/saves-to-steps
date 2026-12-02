---
name: reels-unsave
description: Remove already-processed items from the user's saved lists (Instagram Saved, TikTok Favourites, Facebook Saved, YouTube Watch later) so the saved lists only hold what's still to do. Only touches items that are summarized and already in the Google Sheet. Use when the user says "clear my saved lists", "unsave the processed reels", "/reels-unsave", or as step 4 of reels-weekly.
---

# Unsave processed items

The user asked for this. Once an item is summarized and its row is in the Google Sheet, remove it from the platform's saved list, so the backlog there shrinks and new saves stand out. The sheet keeps the link, so nothing is lost.

**Safety rules:**
- Only unsave ids that `reels.py unsave-queue` lists. That command already checks each one is summarized and synced.
- Click only that item's own save / favourite / Watch later control. Never like, follow, comment, delete or change anything else.
- Never touch Liked videos.
- If `unsave_after_processing` is `false` in `reels/config.json`, skip this whole skill.
- Unsaving also takes the item out of the user's named collections. If the user sorts saves into collections they want to keep (`collections` is set in `reels/config.json`) and `unsave_after_processing` isn't explicitly `true` there, ask before the first unsave; in an unattended run, skip this skill and say why in the report.

On Windows the project Python is `.venv\Scripts\python.exe` (in Git Bash: `.venv/Scripts/python`): use it wherever these steps say `.venv/bin/python`.

## Silence (the user must never hear reels)

Reel pages in the built-in browser autoplay with sound.
- Before the first browser step, run `.venv/bin/python reels/bin/reels.py quiet on` (mutes the computer, remembers the old setting). When the browser steps end, **always** run `reels.py quiet off`, even if a step failed or you stop early. If this skill runs inside reels-weekly or reels-catchup, those already did `quiet on` and will do `quiet off`; skip both here.
- After **every** `navigate` to a platform page, your first `javascript_tool` call must run `reels/collectors/mute.js` (or `unsave.js`, `collect.js` or `images.js`, which include it), so videos stay muted and paused.

## 1. What to unsave

```bash
.venv/bin/python reels/bin/reels.py unsave-queue
```

It prints up to `unsave_per_platform` items per platform (40 by default). Don't go over that: unsaving many items quickly can trip a platform's spam limits.

After each item, record the result:

```bash
.venv/bin/python reels/bin/reels.py unsaved <id> ok
.venv/bin/python reels/bin/reels.py unsaved <id> not-saved          # it wasn't saved any more
.venv/bin/python reels/bin/reels.py unsaved <id> failed "<reason>"  # tried 3 times, then left alone
```

The `<id>` is the library id, e.g. `tiktok:7713240548932472086`. The native id is the part after the colon.

Use the built-in browser, and bring the tab to the front with `tabs_select` before working in it.

## 2. Instagram and TikTok: one page per item

For each item:
1. `navigate` the tab to the item's `url`.
2. Read `reels/collectors/unsave.js` and run its contents with `javascript_tool`, followed in the same call by:
   ```js
   await __reelsUnsaveHere()
   ```
   The page reloads on each navigate, so paste the file every time.
3. **TikTok only: double-check.** TikTok can show the favourite as removed without saving the change. After an `'ok'`, wait 3 seconds, `navigate` to the same url again, paste the file again and run `await __reelsUnsaveHere()` once more. It must now say `'not-saved'`. If it says `'ok'` again (meaning it was still favourited and was clicked a second time), repeat the check once. If it's still favourited after that, record `failed "favourite doesn't stick"`.
4. Record the result: `'ok'`, `'not-saved'` or `'failed: …'`. Record `ok` when the item was saved before and is confirmed gone now. Use `not-saved` only when it wasn't saved to begin with.
5. Wait 3–6 seconds before the next item.

If the result says "signed out", stop this platform and report it.

**TikTok final check:** after the last TikTok item, open the Favourites tab (as reels-collect does) and read the ids in `[data-e2e="favorites-item-list"]`. Any id you just unsaved that's still listed: run it once more. If it's still there next week, the collect step notices and puts it back in the queue automatically.

## 3. Facebook and YouTube: from the list page

1. Open `https://www.facebook.com/saved/` or `https://www.youtube.com/playlist?list=WL`.
2. Paste `reels/collectors/unsave.js` once.
3. Call `await __reelsUnsaveFromList(['<native id>', '<native id>', '<native id>'])` with **at most 3 ids per call**. The browser stops a call after 45 seconds.
4. It returns a map of id → `'ok'` or `'failed: …'`. Record each result.
5. Repeat with the next 3 ids. You don't need to paste the file again unless the page reloaded.

If an item isn't found in the list after scrolling, the helper reports `failed: not found …`. If the item was already unsaved by hand, that's expected. After 3 failures it stops being retried.

## Finish

Report how many items were unsaved per platform, plus any failures with their reasons.
