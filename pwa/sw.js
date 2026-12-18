/* Offline web companion — service worker (Pi-hosted, fully local).
 *
 * The whole app is served by the Pi over HTTPS (same origin as its data API).
 * This precaches the small shell essentials (shell + CSS + Python bundle +
 * images) and runtime-caches everything else same-origin — including the
 * ~13 MB self-hosted Pyodide runtime — into one versioned cache, so the app
 * works fully offline after one online load, with no CDN and no internet.
 *
 * The cache name carries build.json's content hash (which folds in the Pyodide
 * version), so a rebuild or a Pyodide bump drops the old cache on activate.
 */

async function build() {
  const res = await fetch("./build.json", { cache: "no-store" });
  return res.json();
}

function cacheName(build) { return "shfonic-" + build.hash; }

// Small must-haves to precache at install (NOT the big pyodide/ files — those
// are cached on first load by the fetch handler so install never blocks on 13 MB).
function precacheFiles(build) {
  const essentials = ["./", "./index.html", "./sw.js", "./build.json"];
  const listed = (build.files || [])
    .filter((f) => !f.startsWith("pyodide/"))
    .map((f) => "./" + f);
  return [...new Set(essentials.concat(listed))];
}

self.addEventListener("install", (e) => {
  e.waitUntil((async () => {
    const b = await build();
    const cache = await caches.open(cacheName(b));
    await cache.addAll(precacheFiles(b));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (e) => {
  e.waitUntil((async () => {
    const b = await build();
    const keep = cacheName(b);
    for (const key of await caches.keys())
      if (key !== keep) await caches.delete(key);
    // NOTE: deliberately NO clients.claim(). Claiming the already-open page
    // mid-session makes the new worker serve the new bundle.zip while the
    // browser has already applied the OLD worker's app.css — a split-brain of
    // new HTML under old CSS. Without claim, the current page stays fully on the
    // old worker (consistent) until the "Update available" banner reloads it,
    // at which point the new worker serves index.html + app.css + bundle
    // together. A brand-new install becomes offline-capable on its next launch.
  })());
});

// OS "Share to Shfonic Dash": shared files POST here. Stash into OPFS (the app
// re-seeds from OPFS on launch) and hand off to the app.
async function handleShare(req) {
  try {
    const form = await req.formData();
    const files = form.getAll("files");
    const root = await navigator.storage.getDirectory();
    const logs = await root.getDirectoryHandle("logs", { create: true });
    const tracks = await root.getDirectoryHandle("tracks", { create: true });
    for (const f of files) {
      if (!f || !f.name) continue;
      const dir = f.name.endsWith(".json") ? tracks : logs;
      const fh = await dir.getFileHandle(f.name, { create: true });
      const w = await fh.createWritable();
      await w.write(await f.text());
      await w.close();
    }
  } catch (e) { /* fall through regardless */ }
  return Response.redirect("./#/app/sessions", 303);
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);

  if (req.method === "POST" && url.pathname.endsWith("/share-target")) {
    e.respondWith(handleShare(req));
    return;
  }
  if (req.method !== "GET") return;                  // don't cache the data API's writes
  if (url.origin !== self.location.origin) return;   // same-origin only

  // The data API is dynamic — never serve it from cache. A cached profile.json
  // once made Sync pull back a stale profile, and a cached /changes.json
  // (v0.138.0, not on the name list below) made every sync after the first
  // answer "nothing new" from the cache without asking the Pi at all.
  //
  // So the primary rule is not a list of names: every call to the Pi's data
  // API carries the pairing code as a Bearer header (app.js req()), and
  // anything that does is live by definition. The names stay as a second
  // line for requests made without the header.
  if (req.headers.has("Authorization")) return;
  const p = url.pathname;
  if (p.endsWith(".csv") || p.endsWith("index.json") ||
      p.endsWith("changes.json") || p.endsWith("profile.json") ||
      p.endsWith("wheel.json") ||
      p.startsWith("/tracks/") || p.endsWith("status.json")) {
    return; // let it hit the network (the app handles Pi-offline itself)
  }

  async function putInCache(res) {
    if (res && res.ok && res.type === "basic") {
      const b = await build();
      (await caches.open(cacheName(b))).put(req, res.clone());
    }
    return res;
  }

  // CACHE-FIRST for everything cacheable (shell + engine): serve the cached copy
  // instantly, so the app loads offline with no delay. When the Pi is off a
  // network fetch would hang on connection timeout (dead host) — cache-first
  // avoids that entirely. Fresh builds are picked up via the service-worker
  // update path (sw.js is content-hash-stamped → new SW → new cache → the
  // "Update available" banner), NOT by fetching on every request.
  e.respondWith((async () => {
    const hit = await caches.match(req) ||
                (req.mode === "navigate" && await caches.match("./index.html"));
    if (hit) return hit;
    try { return await putInCache(await fetch(req)); }
    catch (err) { return new Response("offline", { status: 503 }); }
  })());
});
