// Lists the user's saved collections on a platform's saved page, so the collect skill can open the
// ones named in reels/config.json "collections". Read-only: it only reads links, never clicks.
//
// Paste this whole file into javascript_tool on the saved page, then call:
//   __reelsCollections()          -> [{ name, url }]   every collection link on the page
//   __reelsFindCollection('Food') -> { name, url } | null   (case-insensitive; also matches a name that starts with it)
//
// Where the collections are listed:
//   instagram  https://www.instagram.com/<user>/saved/          tiles link to /<user>/saved/<slug>/<id>/
//   facebook   https://www.facebook.com/saved/                  left column links to /saved/?list_id=<id> (or /saved/lists/<id>)
//   tiktok     https://www.tiktok.com/@<user> -> Favourites tab -> Collections sub-tab   links to /@<user>/collection/<Name>-<id>
(() => {
  const host = location.hostname;
  const platform = host.includes('tiktok.com') ? 'tiktok'
    : host.includes('instagram.com') ? 'instagram'
    : host.includes('facebook.com') ? 'facebook' : null;
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const firstLine = (el) => clean(((el.innerText || el.getAttribute('aria-label') || '').split('\n').map(clean).filter(Boolean))[0] || '');

  function fromLink(a) {
    let u;
    try { u = new URL(a.getAttribute('href'), location.origin); } catch { return null; }
    let m;
    if (platform === 'instagram' && (m = u.pathname.match(/^\/[^/]+\/saved\/([^/]+)\/(\d+)\/?$/)) && m[1] !== 'all-posts') {
      return { name: firstLine(a) || decodeURIComponent(m[1]).replace(/-/g, ' '), url: u.origin + u.pathname };
    }
    if (platform === 'facebook' && u.pathname.startsWith('/saved') && (u.searchParams.get('list_id') || /\/saved\/lists\/\d+/.test(u.pathname))) {
      return { name: firstLine(a), url: u.href };
    }
    if (platform === 'tiktok' && (m = u.pathname.match(/^\/@[^/]+\/collection\/(.+)-(\d+)\/?$/))) {
      return { name: firstLine(a) || decodeURIComponent(m[1]).replace(/-/g, ' '), url: u.origin + u.pathname };
    }
    return null;
  }

  window.__reelsCollections = () => {
    if (!platform) return { error: 'Not on Instagram, Facebook or TikTok: ' + host };
    const seen = new Map();
    for (const a of document.querySelectorAll('a[href]')) {
      const c = fromLink(a);
      if (c && c.name && !seen.has(c.url)) seen.set(c.url, c);
    }
    return [...seen.values()];
  };

  window.__reelsFindCollection = (name) => {
    const want = clean(name).toLowerCase();
    const all = window.__reelsCollections();
    if (!Array.isArray(all)) return all;
    return all.find((c) => c.name.toLowerCase() === want)
      || all.find((c) => c.name.toLowerCase().startsWith(want))
      || null;
  };
  return 'collections helper installed for ' + platform;
})();
