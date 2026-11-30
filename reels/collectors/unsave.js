// --- silence guard (same as mute.js): reel pages autoplay with sound ---
(() => {
  const hush = (m) => {
    try { m.muted = true; m.volume = 0; m.pause(); } catch (e) {}
  };
  document.querySelectorAll('video, audio').forEach(hush);
  if (window.__reelsMuted) return 'muted (already guarded)';
  window.__reelsMuted = true;
  const P = HTMLMediaElement.prototype;
  const realPlay = P.play;
  P.play = function () {
    try { this.muted = true; this.volume = 0; } catch (e) {}
    return realPlay.apply(this, arguments);
  };
  new MutationObserver(() => document.querySelectorAll('video, audio').forEach((m) => {
    if (!m.muted || m.volume) hush(m);
  })).observe(document.documentElement, { childList: true, subtree: true });
  document.addEventListener('play', (e) => hush(e.target), true);
  document.addEventListener('volumechange', (e) => {
    const m = e.target;
    if (!m.muted || m.volume) { try { m.muted = true; m.volume = 0; } catch (x) {} }
  }, true);
  return 'muted';
})();

// Unsave helper, run in the built-in browser. Removes items the library has ALREADY summarized
// and synced to the sheet (reels.py unsave-queue lists them) from the platform's saved list.
// Paste the whole file once per page load, then:
//
//   On an Instagram post page or a TikTok video/photo page (navigate to the item's url first):
//     await __reelsUnsaveHere()          -> 'ok' | 'not-saved' | 'failed: <reason>'
//
//   On https://www.facebook.com/saved/ or https://www.youtube.com/playlist?list=WL:
//     await __reelsUnsaveFromList(['<native id>', ...])   (at most 3 ids per call: 45 s browser limit)
//       -> { '<native id>': 'ok' | 'failed: <reason>', ... }
//
// It clicks only the platform's own save/unsave control for that one item. Nothing else.
(() => {
  if (window.__reelsUnsaveHere) return 'already installed';
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const host = location.hostname;

  async function waitFor(fn, tries = 20, ms = 600) {
    for (let i = 0; i < tries; i++) {
      const v = fn();
      if (v) return v;
      await sleep(ms);
    }
    return null;
  }

  async function instagram() {
    const found = await waitFor(() => document.querySelector('svg[aria-label="Remove"], svg[aria-label="Save"]'));
    if (!found) return 'failed: no save button (signed out, or Instagram changed the page)';
    await sleep(800);
    const rm = document.querySelector('svg[aria-label="Remove"]');
    if (!rm) return 'not-saved';
    rm.closest('[role=button],button').click();
    const done = await waitFor(() => !document.querySelector('svg[aria-label="Remove"]') && document.querySelector('svg[aria-label="Save"]'), 10, 500);
    return done ? 'ok' : 'failed: still saved after clicking';
  }

  async function tiktok() {
    const fav = () => document.querySelector('[data-e2e="favorite-icon"]');
    if (!(await waitFor(fav))) return 'failed: no favourite button (signed out, or TikTok changed the page)';
    const yellow = () => [...fav().querySelectorAll('svg *')].some((e) => /250,\s*206,\s*21/.test(getComputedStyle(e).fill));
    // The favourited state loads a moment after the button appears.
    if (!(await waitFor(yellow, 8, 600))) return 'not-saved';
    (fav().closest("button") || fav()).click();
    const done = await waitFor(() => !yellow(), 10, 500);
    return done ? 'ok' : 'failed: still favourited after clicking';
  }

  window.__reelsUnsaveHere = async () => {
    if (/login|checkpoint/.test(location.href)) return 'failed: signed out';
    if (host.includes('instagram.com')) return instagram();
    if (host.includes('tiktok.com')) return tiktok();
    return 'failed: use __reelsUnsaveFromList on Facebook and YouTube';
  };

  // Scroll the list until the item's link appears (lists load lazily).
  async function findInList(selector) {
    for (let i = 0; i < 12; i++) {
      const el = document.querySelector(selector);
      if (el) return el;
      window.scrollBy(0, window.innerHeight * 2);
      await sleep(1200);
    }
    return null;
  }

  async function facebookOne(id) {
    const a = await findInList(`[role=main] a[href*="${id}"]`);
    if (!a) return 'failed: not found in Saved (may already be unsaved)';
    let card = a;
    for (let i = 0; i < 10 && card; i++) {
      if (card.querySelector('[role=button][aria-label^="More"]')) break;
      card = card.parentElement;
    }
    const more = card && card.querySelector('[role=button][aria-label^="More"]');
    if (!more) return 'failed: no More menu';
    more.scrollIntoView({ block: 'center' });
    more.click();
    const un = await waitFor(() => [...document.querySelectorAll('[role=menuitem]')].find((m) => /^Unsave/i.test(m.innerText.trim())), 8, 400);
    if (!un) {
      document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      return 'failed: no Unsave in menu';
    }
    un.click();
    const gone = await waitFor(() => !document.querySelector(`[role=main] a[href*="${id}"]`), 10, 400);
    return gone ? 'ok' : 'failed: still listed after Unsave';
  }

  async function youtubeOne(id) {
    const rowSel = () => [...document.querySelectorAll('ytd-playlist-video-renderer')].find((r) => r.querySelector('a#video-title')?.href.includes(id));
    let row = rowSel();
    for (let i = 0; !row && i < 10; i++) {
      window.scrollBy(0, window.innerHeight * 2);
      await sleep(1200);
      row = rowSel();
    }
    if (!row) return 'failed: not found in Watch later (may already be removed)';
    row.querySelector('#menu button, ytd-menu-renderer button').click();
    const sel = 'ytd-menu-service-item-renderer, tp-yt-paper-item, yt-list-item-view-model';
    const rm = await waitFor(() => [...document.querySelectorAll(sel)].find((e) => e.offsetParent && /Remove from Watch later/i.test(e.innerText)), 8, 400);
    if (!rm) return 'failed: no "Remove from Watch later" in menu';
    rm.click();
    const gone = await waitFor(() => !rowSel(), 10, 400);
    return gone ? 'ok' : 'failed: still listed';
  }

  window.__reelsUnsaveFromList = async (ids) => {
    const one = host.includes('facebook.com') ? facebookOne : host.includes('youtube.com') ? youtubeOne : null;
    if (!one) return { error: 'Open facebook.com/saved or the YouTube Watch later playlist first.' };
    const out = {};
    for (const id of ids.slice(0, 3)) {
      out[id] = await one(String(id));
      window.scrollTo(0, 0);
      await sleep(2500 + Math.random() * 2500);
    }
    return out;
  };
  return 'installed';
})();
