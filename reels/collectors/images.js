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

// Image-post helper, run in the built-in browser on any instagram.com or tiktok.com page
// (the signed-in session is needed). Paste once per page load, then:
//
//   await __reelsImages('https://www.instagram.com/p/SHORTCODE/')
//     -> { kind: 'carousel'|'image'|'video', caption, author, images: [url, ...], video: url|null }
//
// Pass the image URLs to: reels.py prepare ID --images URL1 URL2 ...
// Read-only: it fetches the post page and reads it, nothing else.
(() => {
  if (window.__reelsImages) return 'already installed';

  function findKey(obj, key, depth = 0) {
    if (!obj || typeof obj !== 'object' || depth > 40) return null;
    if (key in obj) return obj[key];
    for (const v of Object.values(obj)) {
      const r = findKey(v, key, depth + 1);
      if (r) return r;
    }
    return null;
  }
  const best = (versions) => (versions?.candidates || []).slice().sort((a, b) => b.width - a.width)[0]?.url;

  async function instagram(url) {
    const html = await (await fetch(url, { credentials: 'include', headers: { accept: 'text/html' } })).text();
    const doc = new DOMParser().parseFromString(html, 'text/html');
    for (const s of doc.querySelectorAll('script[type="application/json"]')) {
      if (!s.textContent.includes('xdt_api__v1__media__shortcode__web_info')) continue;
      const info = findKey(JSON.parse(s.textContent), 'xdt_api__v1__media__shortcode__web_info');
      const it = info?.items?.[0];
      if (!it) continue;
      const slides = it.carousel_media?.length ? it.carousel_media : [it];
      return {
        kind: it.media_type === 8 ? 'carousel' : it.media_type === 2 ? 'video' : 'image',
        caption: it.caption?.text || '',
        author: it.user?.username || '',
        images: slides.map((m) => best(m.image_versions2)).filter(Boolean).slice(0, 12),
        video: it.video_versions?.[0]?.url || null, // for reels: pass to reels.py prepare ID --video-url
      };
    }
    return { error: 'Post data not found (signed out, or Instagram changed its page).' };
  }

  async function tiktok(url) {
    const html = await (await fetch(url, { credentials: 'include' })).text();
    const m = html.match(/<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>([\s\S]*?)<\/script>/);
    if (!m) return { error: 'TikTok page data not found.' };
    const item = findKey(JSON.parse(m[1]), 'itemStruct');
    const imgs = item?.imagePost?.images || [];
    return {
      kind: imgs.length ? 'carousel' : 'video',
      caption: item?.desc || '',
      author: item?.author?.uniqueId || '',
      images: imgs.map((i) => i.imageURL?.urlList?.[0]).filter(Boolean).slice(0, 12),
    };
  }

  window.__reelsImages = async (url) => {
    try {
      if (url.includes('instagram.com')) return await instagram(url);
      if (url.includes('tiktok.com')) return await tiktok(url);
      return { error: 'Only Instagram and TikTok image posts need this.' };
    } catch (e) {
      return { error: String(e) };
    }
  };
  return 'installed';
})();
