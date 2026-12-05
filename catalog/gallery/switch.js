// Only visits that started at the family gallery follow the NAS connection.
(() => {
  const gallery = "https://girard.in/tools/pokeprints/";
  const local = "http://127.0.0.1:8765";
  const remote = location.href.startsWith(gallery);
  const following = location.origin === local &&
    new URLSearchParams(location.search).get("gallery") === "1";
  if (!remote && !following) return;

  const uuid = "[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}";
  // Return via the index so a local project absent from this snapshot still
  // lands on a usable page. The fragment stays in the browser.
  if (remote && location.pathname === "/tools/pokeprints/") {
    const returned = location.hash.match(new RegExp("^#project=(" + uuid + ")$"));
    if (returned) {
      const card = document.querySelector('a.card[href$="/' + returned[1] + '/"]');
      if (card) return location.replace(card.href);
      history.replaceState(null, "", location.pathname);
    }
  }
  if (remote && (!/Macintosh/.test(navigator.userAgent) || navigator.maxTouchPoints > 0)) return;

  const id = location.pathname.match(new RegExp("/projects/(" + uuid + ")/?$"))?.[1];
  const probe = new URL("/api/gallery-ready", local);
  if (remote && id) probe.searchParams.set("project", id);
  let checking = false;
  let failures = 0;
  function returnToGallery() {
    if (following && !document.hidden && document.querySelector("#editor")?.hidden) {
      location.replace(gallery + (id ? "#project=" + id : ""));
    }
  }
  async function check() {
    if (checking || document.hidden) return;
    checking = true;
    try {
      const response = await fetch(probe, {
        credentials: "omit",
        redirect: "error",
        targetAddressSpace: "loopback",
        signal: AbortSignal.timeout(5000),
      });
      if (response.status === 503) {
        // The app answered. Another tab is already checking the mount.
        failures = 0;
        return;
      }
      if (!response.ok) throw new Error("Source check unavailable");
      const { ready } = await response.json();
      failures = 0;
      if (document.hidden) return;
      if (remote && ready === true) {
        const target = new URL(id ? "/projects/" + id : "/", local);
        target.searchParams.set("gallery", "1");
        if (id) target.hash = "parts";
        location.replace(target);
      } else if (ready === false) {
        returnToGallery();
      }
    } catch {
      if (++failures >= 2) returnToGallery();
    } finally {
      checking = false;
    }
  }
  setInterval(check, 5000);
  document.addEventListener("visibilitychange", check);
  check();
})();
