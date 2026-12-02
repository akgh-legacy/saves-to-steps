---
name: reels-collect
description: Collect newly saved items from the user's TikTok Favourites, Instagram Saved, Facebook Saved and YouTube Watch later into the local saved-reels library. Use when the user says "collect my saved reels", "check my saves", "/reels-collect", or as step 1 of reels-weekly.
---

# Collect saved items

Reads the user's saved lists in the **built-in browser** (tools `mcp__Claude_Browser__*`), where they are signed in, and adds anything new to `reels/library.json`. Everything here is **read-only**: scroll and read links, never click like, save, unsave, follow or post. Never type passwords or sign in for the user.

All commands run from the project root with the project's Python:

```bash
.venv/bin/python reels/bin/reels.py <command>
```

On Windows the project Python is `.venv\Scripts\python.exe` (in Git Bash: `.venv/Scripts/python`): use it wherever these steps say `.venv/bin/python`.

Settings live in `reels/config.json` (`tiktok_user`, `instagram_user`, `youtube_lists`).

## Silence (the user must never hear reels)

Reel pages in the built-in browser autoplay with sound.
- Before the first browser step, run `.venv/bin/python reels/bin/reels.py quiet on` (mutes the computer, remembers the old setting). When the browser steps end, **always** run `reels.py quiet off`, even if a step failed or you stop early. If this skill runs inside reels-weekly or reels-catchup, those already did `quiet on` and will do `quiet off`; skip both here.
- After **every** `navigate` to a platform page, your first `javascript_tool` call must run `reels/collectors/mute.js` (or `unsave.js`, `collect.js` or `images.js`, which include it), so videos stay muted and paused.

## What to read

Run `reels.py collections` first. It prints the plan for each platform:
- `whole_saved_list: true`: read the whole saved list (the table below), as always.
- `collections`: named collections to read on their own pages too (see "Collections" below). Reading them files each item under its collection, so it gets that collection's summary mode.
- `skipped_platforms`: don't open these at all.

With the default settings (`collections` empty), every platform reads its whole saved list and there are no collections: nothing changes.

## Where each list lives

| Platform | Open | Then |
|---|---|---|
| tiktok | `https://www.tiktok.com/@<tiktok_user>` | Click the Favourites tab: `document.querySelector('[data-e2e="favorites-tab"]').click()`, wait ~3 s. Stay on its **Posts** sub-tab. |
| instagram | `https://www.instagram.com/<instagram_user>/saved/all-posts/` | Nothing |
| facebook | `https://www.facebook.com/saved/` | Nothing |
| youtube | `https://www.youtube.com/playlist?list=<id>` for each id in `youtube_lists` (`WL` = Watch later, `LL` = Liked videos) | Nothing |

## For each platform

Only for platforms in the plan with `whole_saved_list: true`. (For `collections`, see the next section.)

1. Open the page in a built-in browser tab (`preview_start` with the URL the first time, `navigate` after), and **bring that tab to the front** with `tabs_select`. Background tabs don't load their lists: TikTok shows "Posts 0". Wait about 4 seconds for it to load.
2. Get the ids already at the top of the list last time:
   `reels.py known <platform> --recent 80` (prints a JSON array).
3. Read `reels/collectors/collect.js` and run its full contents with `javascript_tool` on that tab, followed in the same call by:
   ```js
   await __reelsCollect({ known: <the array from step 2>, knownStop: 12, budgetMs: 35000 })
   ```
   - `{error: 'Signed out: …'}`: the user is logged out of that platform. Note it, skip the platform, and carry on with the others. **Do not try to sign in.**
   - The browser stops any single call after 45 seconds, so keep `budgetMs` at 35000 and loop with separate calls, not inside one call.
   - `done: false`: call `await __reelsCollect({ known: [...], budgetMs: 35000 })` again (no need to re-paste the script) until `done` is true.
   - The first time a platform is collected, `known` is `[]`, so it scrolls to the end of the list. TikTok has about 700 favourites, so that takes several calls.
4. Pull the results in pages of 300 and pipe each page into the library:
   - Run `__reelsCompact(0, 300)`, then `__reelsCompact(300, 300)`, and so on until a page returns `[]`.
   - Each call returns a JSON string. Pass it unchanged:
     ```bash
     .venv/bin/python reels/bin/reels.py add --platform tiktok --list "Favourites" <<'EOF'
     <the string>
     EOF
     ```
   - For YouTube, use `--list WL` (or the playlist id).
5. Record each platform's `new` count from the output.

Collector rows for Facebook `share-…` links need their full URL. If `__reelsCompact` rows start with `share-`, use `__reelsPage()` for those rows instead and pipe the full objects. `add` accepts both forms.

## Collections

For each collection in the plan (after the whole list, if `whole_saved_list` is true):
1. If it has a `url`, open that. Otherwise open the platform's collections page, run `reels/collectors/mute.js`, then run the contents of `reels/collectors/collections.js` followed by `__reelsFindCollection('<name>')`:
   - Instagram: `https://www.instagram.com/<instagram_user>/saved/`
   - Facebook: `https://www.facebook.com/saved/`
   - TikTok: the Favourites tab as above, then its **Collections** sub-tab (click the tab whose text is "Collections").
   - YouTube: give the playlist's `url` in the settings, or put its id in `youtube_lists`.
   If it returns `null`, run `__reelsCollections()` to see the names on the page. Report the mismatch ("Collection 'Food' not found on Instagram; found: Recipes, Travel") and skip that collection. Never create or rename collections.
2. `navigate` to the collection's url, bring the tab to the front, and wait about 4 seconds.
3. Same as steps 2–4 above, with two changes:
   - Get the known ids with `reels.py known <platform> --collection "<name>"`.
   - Pipe the rows with `reels.py add --platform <platform> --collection "<name>"` instead of `--list`. Use the collection's `name` exactly as written in the settings, so the summary mode matches.

## Finish

Run `reels.py status`. Report one line per platform:
- how many new saves were found,
- or that the platform was skipped because the user is signed out (and which page they need to sign in on).
