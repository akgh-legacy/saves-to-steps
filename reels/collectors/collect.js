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

// Saved-list collector, run inside the built-in browser on a platform's saved page.
// Paste this whole file into javascript_tool once per page load, then call:
//
//   await __reelsCollect({ known: [...native ids already in the library], knownStop: 12, budgetMs: 35000 })
//     -> { platform, found, newCount, done, reason }
//   __reelsCompact(0, 300) -> JSON string of [id, type letter, author, rank] rows (pipe to reels.py add --platform X)
//   __reelsPage(0, 150)   -> full rows [{ id, url, type, author, caption, rank }]
//
// It only scrolls and reads links. It never clicks like, save, follow or anything else.
(() => {
  if (window.__reelsCollect) return 'already installed';

  const host = location.hostname;
  const platform = host.includes('tiktok.com') ? 'tiktok'
    : host.includes('instagram.com') ? 'instagram'
    : host.includes('facebook.com') ? 'facebook'
    : host.includes('youtube.com') ? 'youtube' : null;

  const abs = (href) => { try { return new URL(href, location.origin); } catch { return null; } };
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim().slice(0, 160);

  const ADAPTERS = {
    tiktok(a) {
      const u = abs(a.getAttribute('href'));
      const m = u && u.pathname.match(/^\/@([^/]+)\/(video|photo)\/(\d+)/);
      if (!m) return null;
      return { id: m[3], type: m[2] === 'photo' ? 'photo' : 'video', url: `https://www.tiktok.com/@${m[1]}/${m[2]}/${m[3]}`, author: /^\d+$/.test(m[1]) ? '' : m[1] };
    },
    instagram(a) {
      const u = abs(a.getAttribute('href'));
      const m = u && u.pathname.match(/^\/(?:[^/]+\/)?(p|reel|reels|tv)\/([\w-]+)/);
      if (!m) return null;
      return { id: m[2], type: m[1] === 'p' ? 'post' : 'reel', url: `https://www.instagram.com/p/${m[2]}/` };
    },
    facebook(a) {
      const u = abs(a.getAttribute('href'));
      if (!u || !u.hostname.endsWith('facebook.com')) return null;
      let m;
      if ((m = u.pathname.match(/\/reel\/(\d+)/))) return { id: m[1], type: 'reel', url: `https://www.facebook.com/reel/${m[1]}` };
      if (u.pathname.startsWith('/watch') && u.searchParams.get('v')) return { id: u.searchParams.get('v'), type: 'video', url: `https://www.facebook.com/watch/?v=${u.searchParams.get('v')}` };
      if ((m = u.pathname.match(/\/videos\/(?:[^/]+\/)?(\d+)/))) return { id: m[1], type: 'video', url: `https://www.facebook.com/watch/?v=${m[1]}` };
      if ((m = u.pathname.match(/^\/share\/([rv])\/([\w-]+)/))) return { id: 'share-' + m[2], type: m[1] === 'r' ? 'reel' : 'video', url: `https://www.facebook.com${u.pathname}` };
      return null;
    },
    youtube(a) {
      const u = abs(a.getAttribute('href'));
      if (!u) return null;
      let m;
      if (u.pathname === '/watch' && u.searchParams.get('v')) return { id: u.searchParams.get('v'), type: 'video', url: `https://www.youtube.com/watch?v=${u.searchParams.get('v')}` };
      if ((m = u.pathname.match(/^\/shorts\/([\w-]{6,})/))) return { id: m[1], type: 'short', url: `https://www.youtube.com/shorts/${m[1]}` };
      return null;
    },
  };

  // Best-effort caption/creator from the card around the link (the processor fills in the real ones).
  function context(a) {
    let el = a;
    for (let i = 0; i < 6 && el.parentElement; i++) {
      el = el.parentElement;
      if ((el.innerText || '').length > 20) break;
    }
    const lines = (el.innerText || '').split('\n').map((l) => l.trim()).filter(Boolean)
      .filter((l) => !/^(\d{1,2}:)?\d{1,2}:\d{2}$|^Add to Collection$|^\d+(\.\d+)?[KkMm]?$|^Saved from /i.test(l));
    const out = { caption: clean(a.getAttribute('aria-label') || a.title || lines[0] || '') };
    if (platform === 'facebook') {
      const by = lines.find((l) => /^(Reels?|Videos?|Posts?) • /.test(l));
      if (by) out.author = clean(by.split(' • ').slice(1).join(' • '));
    }
    if (platform === 'youtube') {
      const ch = el.querySelector('ytd-channel-name a, #channel-name a, #byline a');
      if (ch) out.author = clean(ch.innerText);
      const t = el.querySelector('#video-title');
      if (t) out.caption = clean(t.innerText || t.title);
    }
    return out;
  }

  // Only read the saved list itself. Pages also hold hidden panels (TikTok's notification
  // inbox, recommendations) whose links are not saves.
  function listRoot() {
    if (platform === 'tiktok') {
      return document.querySelector('[data-e2e="favorites-item-list"]')
        // A collection's own page (/@user/collection/Name-id) uses a different grid.
        || (location.pathname.includes('/collection/') ? (document.querySelector('[data-e2e*="collection"][data-e2e*="list"]') || document.querySelector('main')) : null);
    }
    if (platform === 'youtube') return document.querySelector('ytd-playlist-video-list-renderer');
    if (platform === 'facebook') return document.querySelector('[role="main"]') || document;
    return document.querySelector('main') || document;
  }

  const seen = new Map(); // id -> row, in page order (newest saved first)

  function scan() {
    const adapter = ADAPTERS[platform];
    let added = 0;
    const root = listRoot();
    if (!root) return 0;
    for (const a of root.querySelectorAll('a[href]')) {
      const info = adapter(a);
      if (!info || seen.has(info.id)) continue;
      seen.set(info.id, { ...info, ...context(a), ...(info.author ? { author: info.author } : {}), rank: seen.size });
      added++;
    }
    return added;
  }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  window.__reelsCollect = async ({ known = [], knownStop = 12, budgetMs = 35000, maxItems = 5000 } = {}) => {
    if (!platform) return { error: 'Not on a supported site: ' + host };
    if (/login|accounts\.google|checkpoint/.test(location.href)) return { error: 'Signed out: ' + location.href };
    if (!listRoot()) return { error: platform === 'tiktok' ? 'Favourites grid not found: open the Favourites tab (and bring the tab to the front) first.' : 'Saved list not found on this page.' };
    const knownSet = new Set(known.map(String));
    const t0 = Date.now();
    let idle = 0;
    let reason = '';
    scan();
    while (true) {
      // Stop once we've reached items already in the library (the list is newest first).
      const rows = [...seen.values()];
      let streak = 0;
      for (let i = rows.length - 1; i >= 0 && knownSet.has(rows[i].id); i--) streak++;
      const knownInView = rows.filter((r) => knownSet.has(r.id)).length;
      if (knownSet.size && knownInView >= knownStop && streak >= Math.min(knownStop, 4)) { reason = 'reached already-collected items'; break; }
      if (seen.size >= maxItems) { reason = 'maxItems'; break; }
      if (idle >= 6) { reason = 'end of list'; break; }
      if (Date.now() - t0 > budgetMs) { reason = 'time budget (call again to continue)'; break; }
      const scroller = document.scrollingElement;
      const before = scroller.scrollHeight;
      window.scrollTo(0, scroller.scrollHeight);
      // TikTok/YouTube sometimes scroll an inner container instead.
      document.querySelectorAll('[data-e2e="user-post-item-list"], ytd-app #contents').forEach((c) => c.scrollIntoView?.({ block: 'end' }));
      await sleep(1400 + Math.random() * 1100);
      const added = scan();
      idle = added || scroller.scrollHeight > before ? 0 : idle + 1;
    }
    const all = [...seen.values()];
    return {
      platform,
      found: all.length,
      newCount: all.filter((r) => !knownSet.has(r.id)).length,
      done: !reason.startsWith('time budget'),
      reason,
    };
  };

  window.__reelsPage = (start = 0, size = 150) => [...seen.values()].slice(start, start + size).map((r) => ({ platform, ...r }));
  // Compact rows for big lists: [id, type letter, author, rank]. reels.py add --platform X rebuilds the URLs.
  window.__reelsCompact = (start = 0, size = 300) => JSON.stringify([...seen.values()].slice(start, start + size).map((r) => [r.id, r.type[0], r.author || '', r.rank]));
  return 'installed for ' + platform;
})();
