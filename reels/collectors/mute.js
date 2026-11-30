// Silence guard for the built-in browser. Reel pages autoplay with sound, and the user hears it.
// Run this as the FIRST javascript_tool call after EVERY navigate to a platform page
// (unsave.js, collect.js and images.js also run it themselves). It mutes and pauses every
// video/audio element now and any that appear later, and makes play() always start muted.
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
