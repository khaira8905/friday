// Round 7 resume: the panel page has exactly one script, Friday's own bundle from /ui/js/. Anything else in the
// page (an inline script, or one from another host) was put there by a program on this PC that rewrites web pages
// (seen on 2026-11-01: an ad filter injecting ~200 KB of script into Chrome pages on 127.0.0.1). Tell the user once.
(function tamperCheck() {
  const own = location.origin + "/ui/js/";
  const foreign = [...document.scripts].filter((s) => !(s.src && s.src.startsWith(own)));
  if (!foreign.length) return;
  const hosts = [];
  for (const s of foreign) {
    let h = "inline";
    try { if (s.src) h = new URL(s.src).hostname; } catch (e) { h = "unknown"; }
    if (!hosts.includes(h)) hosts.push(h);
  }
  api("/api/tamper", {count: foreign.length, hosts: hosts.slice(0, 5)}).catch(() => {});
})();
