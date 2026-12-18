/* Offline web companion — Pyodide shell (ROADMAP Phase 12).
 *
 * Boots the canonical pure-stdlib `sessionlog` engine in the browser under
 * Pyodide and renders pages with the SAME web_app.render_* functions the Pi
 * server uses (dispatched by core.webapp_pwa.route). Session CSVs and track
 * maps the user imports live in OPFS on the device; nothing here talks to a
 * network once the shell + bundle are cached, so it works fully offline.
 *
 * Data flow:
 *   OPFS /logs,/tracks  ──load──▶  Pyodide MEMFS /logs,/tracks  ──▶  engine
 *   file import  ──▶  OPFS + MEMFS  ──▶  records.sync()  ──▶  re-render
 */
"use strict";

const LOGS = "/logs";
const TRACKS = "/tracks";
const BUNDLE = "/bundle";

let pyodide = null;
let pwa = null;        // core.webapp_pwa module proxy
let booted = false;

const $ = (id) => document.getElementById(id);
const boot = $("boot"), bootmsg = $("bootmsg"), app = $("app");
const viewer = $("viewer"), vclose = $("vclose"), backbtn = $("backbtn");
const restoreinput = $("restoreinput");
let bkScope = "all";                 // backup/restore scope (all|sessions|tracks)

function say(msg) { if (bootmsg) bootmsg.textContent = msg; }

/* ── OPFS helpers (persistent on-device storage) ──────────────────────── */

async function opfsDir(name) {
  const root = await navigator.storage.getDirectory();
  return root.getDirectoryHandle(name, { create: true });
}

async function opfsList(dirHandle) {
  const out = [];
  for await (const [name, handle] of dirHandle.entries()) {
    if (handle.kind === "file") out.push(name);
  }
  return out;
}

async function opfsRead(dirHandle, name) {
  const fh = await dirHandle.getFileHandle(name);
  return (await fh.getFile()).text();
}

async function opfsWrite(dirHandle, name, text) {
  const fh = await dirHandle.getFileHandle(name, { create: true });
  const w = await fh.createWritable();
  await w.write(text);
  await w.close();
}

async function opfsDelete(dirHandle, name) {
  try { await dirHandle.removeEntry(name); } catch (e) {}
}

// sha256 (first 16 hex) of a stored file's bytes, matching the Pi's
// _session_meta hash, so sync can tell an edited-in-place session from an
// unchanged one. null if absent or crypto is unavailable (insecure context).
async function opfsHash(dirHandle, name) {
  try {
    if (!(crypto && crypto.subtle)) return null;
    const fh = await dirHandle.getFileHandle(name);
    const buf = await (await fh.getFile()).arrayBuffer();
    const dig = await crypto.subtle.digest("SHA-256", buf);
    return [...new Uint8Array(dig)].map((b) => b.toString(16).padStart(2, "0"))
      .join("").slice(0, 16);
  } catch (e) { return null; }
}

/* ── Pyodide boot ─────────────────────────────────────────────────────── */

async function loadBundle() {
  say("Bringing telemetry online…");
  const res = await fetch("./py/bundle.zip");
  if (!res.ok) throw new Error("bundle fetch failed");
  const buf = await res.arrayBuffer();
  pyodide.FS.mkdirTree(BUNDLE);
  pyodide.unpackArchive(buf, "zip", { extractDir: BUNDLE });
  pyodide.runPython(`import sys; sys.path.insert(0, "${BUNDLE}")`);
}

// Whether persistent on-device storage (OPFS) is usable. Private browsing and
// some older/embedded browsers block it — the app still runs, just can't
// persist imported/synced data across launches (it warns and works read-only).
let opfsOK = true;

async function seedFromOPFS() {
  // The Pyodide working dirs always exist (in-memory); OPFS just persists them.
  pyodide.FS.mkdirTree(LOGS);
  pyodide.FS.mkdirTree(TRACKS);
  try {
    const logsDir = await opfsDir("logs");
    const tracksDir = await opfsDir("tracks");
    for (const name of await opfsList(logsDir)) {
      if (name.endsWith(".csv"))
        pyodide.FS.writeFile(`${LOGS}/${name}`, await opfsRead(logsDir, name));
    }
    for (const name of await opfsList(tracksDir)) {
      if (name.endsWith(".json"))
        pyodide.FS.writeFile(`${TRACKS}/${name}`, await opfsRead(tracksDir, name));
    }
    try {   // starred sessions — sidecar next to the CSVs, absent until one is set
      pyodide.FS.writeFile(`${LOGS}/.favourites.json`,
                           await opfsRead(logsDir, ".favourites.json"));
    } catch (e) { /* nothing starred yet */ }
    try {
      const root = await navigator.storage.getDirectory();
      pyodide.FS.writeFile(`${BUNDLE}/config.json`, await opfsRead(root, "config.json"));
    } catch (e) { /* no saved config yet */ }
  } catch (e) {
    // OPFS unavailable (e.g. private browsing) — boot anyway, no persistence.
    opfsOK = false;
    console.warn("OPFS unavailable — data won't persist across launches", e);
  }
}

async function reindex() {
  await pyodide.runPythonAsync(`
from sessionlog import records, trackmap
records.set_cache_dir("${LOGS}")
records.sync()
trackmap.set_tracks_dir("${TRACKS}")
`);
}

async function bootPyodide() {
  say("Firing up the engine…");
  // Pyodide is self-hosted by the Pi (./pyodide/), not a CDN — no internet.
  pyodide = await loadPyodide({ indexURL: "./pyodide/" });
  // sqlite3 is unvendored from Pyodide's stdlib — load the vendored package
  // (sessionlog.records uses it). Served from ./pyodide/, no CDN.
  await pyodide.loadPackage("sqlite3");
  await loadBundle();
  await seedFromOPFS();
  pwa = pyodide.pyimport("core.webapp_pwa");
  pwa.init(LOGS, TRACKS);
  await reindex();
  booted = true;
}

/* ── routing / rendering ──────────────────────────────────────────────── */

function runScripts(container) {
  // innerHTML never executes <script>; re-create them so injected pages
  // (settings toggles, share copy button, inline charts) come alive.
  container.querySelectorAll("script").forEach((old) => {
    const s = document.createElement("script");
    for (const a of old.attributes) s.setAttribute(a.name, a.value);
    s.textContent = old.textContent;
    old.replaceWith(s);
  });
}

function showViewer(html) {
  viewer.srcdoc = html;
  viewer.classList.add("show");
  // The viewer's own top bar carries Back (routed through us via postMessage),
  // so no separate hovering back button is shown.
}

function hideViewer() {
  viewer.classList.remove("show");
  vclose.classList.remove("show");
  viewer.srcdoc = "";
}

async function render(url) {
  if (!booted) return;
  const out = JSON.parse(pwa.route(url));
  // The renderers use the Pi's absolute /app/img/... asset paths — in <img src>,
  // in CSS mask url() (the helmet avatar), and inside inline <script> that build
  // preview masks. Remap them all to the served /pwa/img/ with a string replace.
  const html = out.html.split("/app/img/").join("/pwa/img/");
  if (out.full) { showViewer(html); return; }
  hideViewer();
  const doc = new DOMParser().parseFromString(html, "text/html");
  const main = doc.querySelector("main .wrap") || doc.body;
  app.innerHTML = main.innerHTML;
  runScripts(app);
  if (window.applyPrefs) window.applyPrefs();
  window.scrollTo(0, 0);

  const path = new URL(url, location.origin).pathname;
  const isHome = path === "/app" || path === "/";
  // Back button on every screen except the home hub.
  if (backbtn) backbtn.classList.toggle("show", !isHome);
  // Sync lives on the home hub (Import + backup/restore moved to Settings).
  if (isHome) {
    const row = document.createElement("div");
    row.className = "sec btnrow";
    row.innerHTML = '<a class="bigbtn ghost" id=synclink href="#sync">Sync</a>';
    app.appendChild(row);
    updateSyncBadge();
  }
  if (path === "/app/settings") wireSettings();
}

function navigate(url, push = true) {
  if (push) history.pushState({ url }, "", "#" + url);
  render(url);
}

/* ── interception: links, driver form, import ─────────────────────────── */

function currentFromHash() {
  const h = location.hash.replace(/^#/, "");
  return h || "/app";
}

// One level up in the menu hierarchy (deterministic — never browser history).
function parentOf(path) {
  path = (path || "/app").split("?")[0];
  if (/^\/app\/session\/[^/]+$/.test(path)) return "/app/sessions";
  if (/^\/app\/trophy\//.test(path)) return "/app/trophies";
  return "/app";               // all other pages sit under the home hub
}

// Full-screen viewers (session map / track editor) are transient OVERLAYS —
// shown without a history entry, so closing them just hides the overlay and the
// page underneath is still there (no history loop).
function isViewerLink(href) {
  return href.endsWith("/lines") || href.endsWith("/map");
}

document.addEventListener("click", (e) => {
  const a = e.target.closest("a");
  if (!a) return;
  const href = a.getAttribute("href") || "";
  if (href === "#import") { e.preventDefault(); $("fileinput").click(); return; }
  if (href === "#sync") { e.preventDefault(); syncFromPi(); return; }
  if (href.startsWith("/app")) {
    e.preventDefault();
    if (isViewerLink(href)) render(href);   // overlay — no navigation/history
    else navigate(href);
  }
});

document.addEventListener("submit", async (e) => {
  const form = e.target;
  const action = form.getAttribute("action") || "";
  // Every form in the offline app must be handled HERE. There is no server to
  // post to: the pages are rendered locally by Pyodide, so a form left to the
  // browser does a real network POST to the Pi with no session cookie and
  // comes back {"error":"forbidden"}.
  const notes = action.match(/^\/app\/session\/(.+)\/notes$/);
  if (notes) { e.preventDefault(); await saveNotes(form, decodeURIComponent(notes[1])); return; }
  const fav = action.match(/^\/app\/session\/(.+)\/favourite$/);
  if (fav) { e.preventDefault(); await toggleFavourite(decodeURIComponent(fav[1])); return; }
  if (!action.includes("/driver/save")) return;   // only the profile editor
  e.preventDefault();
  const data = {};
  new FormData(form).forEach((v, k) => { data[k] = v; });
  const proxy = pyodide.toPy(data);
  pyodide.globals.set("incoming", proxy);
  // Assemble the profile exactly like the server's _web_save_driver — the
  // helmet is a nested dict built from the separate form fields, not flat keys
  // (passing the raw form dropped everything to defaults).
  await pyodide.runPythonAsync(`
from core import config_store
_d = dict(incoming)
def _g(k): return (_d.get(k) or "")
_prof = {
  "name": _g("name"), "experience": _g("experience"),
  "discipline": _g("discipline"), "goal": _g("goal"),
  "avatar_kind": _g("avatar_kind"),
  "avatar_helmet": {"base": _g("helmet_base"), "visor": _g("helmet_visor"),
                    "accent": _g("helmet_accent"), "pattern": _g("helmet_pattern")},
}
config_store.set_profile(config_store.load(), _prof)
`);
  proxy.destroy();
  // Persist the written config back to OPFS.
  try {
    const cfgText = pyodide.FS.readFile(`${BUNDLE}/config.json`, { encoding: "utf8" });
    const root = await navigator.storage.getDirectory();
    await opfsWrite(root, "config.json", cfgText);
  } catch (err) { console.warn("config persist failed", err); }
  markDirty("profile");            // flag; auto-pushed now if the Pi is live
  navigate("/app/driver?saved=1");
  autoPush();
});

// Driver notes + the exclude-from-calculations flag. Written straight into the
// on-device copy of the session CSV (the same X / N rows the Pi appends), then
// flagged for push — so it works offline and lands on the Pi the moment it's
// reachable, exactly like an edited track map.
async function saveNotes(form, file) {
  const data = new FormData(form);
  pyodide.globals.set("note_file", file);
  pyodide.globals.set("note_text", (data.get("notes") || "").toString());
  pyodide.globals.set("note_excl", data.get("excluded") ? 1 : 0);
  try {
    await pyodide.runPythonAsync(`
from core import session_notes
from sessionlog.parser import parse
_p = "${LOGS}/" + note_file
with open(_p, encoding="utf-8") as _f:
    _session = parse(_f.read(), note_file)
session_notes.save(_p, note_text, bool(note_excl), session=_session)
`);
    // Persist the edited CSV out of the Pyodide FS into OPFS, or the note is
    // lost on the next boot (OPFS is the durable archive; the FS is a cache).
    const text = pyodide.FS.readFile(`${LOGS}/${file}`, { encoding: "utf8" });
    await opfsWrite(await opfsDir("logs"), file, text);
    markDirty("session:" + file);
  } catch (err) {
    console.warn("notes save failed", err);
    alert("Could not save those notes.");
    return;
  }
  navigate("/app/session/" + encodeURIComponent(file) + "?saved=1");
  autoPush();
}

// The session star. Favourites are companion-side metadata the Pi never reads
// (sessionlog.records keeps them in .favourites.json next to the CSVs), so this
// one saves locally and is never pushed — there is nothing on the Pi to push to.
async function toggleFavourite(file) {
  pyodide.globals.set("fav_file", file);
  try {
    await pyodide.runPythonAsync(`
from sessionlog import records
records.set_cache_dir("${LOGS}")
records.set_favourite(fav_file, not records.is_favourite(fav_file))
`);
    const text = pyodide.FS.readFile(`${LOGS}/.favourites.json`, { encoding: "utf8" });
    await opfsWrite(await opfsDir("logs"), ".favourites.json", text);
  } catch (err) {
    console.warn("favourite toggle failed", err);
    return;
  }
  render(currentFromHash());        // redraw the star in place, no history entry
}

$("fileinput").addEventListener("change", async (e) => {
  const files = [...e.target.files];
  e.target.value = "";
  if (!files.length) return;
  say("Importing…"); boot.classList.remove("hide");
  const logsDir = await opfsDir("logs");
  const tracksDir = await opfsDir("tracks");
  let added = 0;
  for (const f of files) {
    const text = await f.text();
    if (f.name.endsWith(".csv")) {
      await opfsWrite(logsDir, f.name, text);
      pyodide.FS.writeFile(`${LOGS}/${f.name}`, text);
      markLocalImport(f.name);      // protect from the Pi delete-reconcile
      added++;
    } else if (f.name.endsWith(".json")) {
      await opfsWrite(tracksDir, f.name, text);
      pyodide.FS.writeFile(`${TRACKS}/${f.name}`, text);
      added++;
    }
  }
  await reindex();
  boot.classList.add("hide");
  navigate("/app/sessions");
});

/* ── auto-pull sync from the Pi (same origin, Bearer token) ───────────── */

// The paired URL (QR on the Pi) carries ?key=<token>; stash it and strip it
// from the address bar. Used as the Bearer token for the same-origin data API.
function captureKey() {
  const u = new URL(location.href);
  const key = u.searchParams.get("key");
  if (key) {
    localStorage.setItem("pi_token", key);
    u.searchParams.delete("key");
    history.replaceState(null, "", u.pathname + u.search + u.hash);
  }
}

// Pairing token: the Pi injects it into the page (window.PI_TOKEN) so an
// installed Home-Screen app is always paired; fall back to a ?key= captured
// into localStorage for the QR flow.
function piToken() {
  return window.PI_TOKEN || localStorage.getItem("pi_token") || "";
}

/* ── local-import tracking (sessions imported here, never on the Pi) ─────
   The delete-reconcile in syncFromPi removes local sessions the Pi no longer
   lists. Sessions imported directly into this app (file/share) were never on
   the Pi, so they must be protected from that sweep — record their names. */

function localImportSet() {
  try { return new Set(JSON.parse(localStorage.getItem("local_imports") || "[]")); }
  catch (e) { return new Set(); }
}
function markLocalImport(name) {
  try {
    const s = localImportSet();
    s.add(name);
    localStorage.setItem("local_imports", JSON.stringify([...s]));
  } catch (e) {}
}

/* ── local-changes tracking (edits made offline, not yet pushed) ───────── */

function dirtyKeys() {
  try { return Object.keys(JSON.parse(localStorage.getItem("dirty") || "{}")); }
  catch (e) { return []; }
}
function markDirty(kind) {
  try {
    const d = JSON.parse(localStorage.getItem("dirty") || "{}");
    d[kind] = true;
    localStorage.setItem("dirty", JSON.stringify(d));
  } catch (e) {}
  updateSyncBadge();
}
function clearDirty(kind) {
  try {
    const d = JSON.parse(localStorage.getItem("dirty") || "{}");
    delete d[kind];
    localStorage.setItem("dirty", JSON.stringify(d));
  } catch (e) {}
  updateSyncBadge();
}
// A dot on the Sync tab when there are local edits waiting to push to the Pi.
function updateSyncBadge() {
  const link = $("synclink");
  if (!link) return;
  const dirty = dirtyKeys().length > 0;
  link.classList.toggle("dirty", dirty);
  link.title = dirty ? "Local changes to push to your Shfonic Dash"
                     : "Sync with your Shfonic Dash";
}

// The active sync's abort controller — the Cancel button aborts it, and each
// request is also cancelled by it (in addition to its own timeout).
let syncCtrl = null;

// One request to the Pi's Bearer API, with a fast timeout (an off Pi otherwise
// hangs on the connection timeout) and Cancel-button abort wiring.
async function req(path, opts) {
  const tok = piToken();
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), (opts && opts.timeout) || 8000);
  const onCancel = () => ctrl.abort();
  if (syncCtrl) syncCtrl.signal.addEventListener("abort", onCancel);
  const headers = Object.assign(
    tok ? { Authorization: "Bearer " + tok } : {}, (opts && opts.headers) || {});
  let res;
  try {
    // no-store: every call here is live data from the Pi. The service worker
    // already passes Bearer requests through; this keeps the browser's own
    // HTTP cache out of it too.
    res = await fetch(path, Object.assign({ signal: ctrl.signal, cache: "no-store" },
                                          opts, { headers }));
  } catch (e) {
    if (syncCtrl && syncCtrl.signal.aborted) throw new Error("cancelled");
    throw new Error("can't reach the Pi");     // timed out or network error
  } finally {
    clearTimeout(timer);
    if (syncCtrl) syncCtrl.signal.removeEventListener("abort", onCancel);
  }
  if (res.status === 401) throw new Error("not paired — open the app from the Pi's QR");
  if (!res.ok) throw new Error("Pi returned " + res.status);
  return res;
}

function pull(path) { return req(path); }

/* ── backup / restore / diagnostics (Settings) ────────────────────────── */

// Fetch a file from the Pi and hand it to the OS to save (share sheet on iOS →
// Files/iCloud, or a normal download elsewhere).
async function downloadFile(path, name) {
  try {
    const res = await req(path, { timeout: 120000 });
    const blob = await res.blob();
    const file = new File([blob], name, { type: blob.type || "application/octet-stream" });
    if (navigator.canShare && navigator.canShare({ files: [file] })) {
      await navigator.share({ files: [file] });
    } else {
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    }
  } catch (e) {
    if (e && e.name === "AbortError") return;   // user cancelled the share sheet
    alert("Couldn't fetch that from your Shfonic Dash — is it on?");
  }
}

if (restoreinput) restoreinput.addEventListener("change", async (e) => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  say("Restoring to your Shfonic Dash…"); boot.classList.remove("hide");
  try {
    const buf = await f.arrayBuffer();
    const res = await req("/restore?scope=" + bkScope, {
      method: "PUT", body: buf,
      headers: { "Content-Type": "application/zip" }, timeout: 180000 });
    const out = await res.json();
    boot.classList.add("hide");
    await syncFromPi(true);                     // pull the restored data down
    alert("Restored " + (out.restored || 0) + " file(s) to your Shfonic Dash.");
  } catch (err) {
    boot.classList.add("hide"); render(currentFromHash());
    alert("Restore failed — is your Shfonic Dash on?");
  }
});

// Wire the Settings backup/restore/diagnostics controls (present only there).
function wireSettings() {
  bkScope = "all";
  const row = $("bk-scope");
  if (row) row.onclick = (e) => {
    const o = e.target.closest(".opt"); if (!o) return;
    [].forEach.call(row.children, (c) => c.classList.toggle("on", c === o));
    bkScope = o.dataset.v;
  };
  const dl = $("bk-download");
  if (dl) dl.onclick = () =>
    downloadFile("/backup.zip?scope=" + bkScope, "shfonic-" + bkScope + ".zip");
  const rs = $("bk-restore");
  if (rs) rs.onclick = () => restoreinput.click();
  const lg = $("bk-logs");
  if (lg) lg.onclick = () => downloadFile("/applog.txt", "shfonic-log.txt");
}

function pushJson(path, body) {
  return req(path, { method: "PUT", body,
    headers: { "Content-Type": "application/json" } });
}

// Push all locally-dirty items (profile + edited track maps) to the Pi.
async function pushDirty() {
  if (dirtyKeys().includes("profile")) {
    const info = JSON.parse(await pyodide.runPythonAsync(`
import json
from core import config_store
cfg = config_store.load()
name = ((cfg.get("profile") or {}).get("name") or "").strip()
json.dumps({"name": name, "profile": config_store.profile(cfg)})`));
    // Only push a real profile — never let an empty/default one clobber the Pi.
    if (info.name) await pushJson("/profile.json", JSON.stringify(info.profile));
    clearDirty("profile");       // clear either way (empty → let the pull win)
  }
  for (const k of dirtyKeys()) {             // edited track maps
    if (!k.startsWith("track:")) continue;
    const file = k.slice(6);
    const map = await opfsRead(await opfsDir("tracks"), file);
    await pushJson("/tracks/" + file, map);
    clearDirty(k);
  }
  for (const k of dirtyKeys()) {             // sessions with edited driver notes
    if (!k.startsWith("session:")) continue;
    const file = k.slice(8);
    const csv = await opfsRead(await opfsDir("logs"), file);
    await req("/" + file, { method: "PUT", body: csv,
                            headers: { "Content-Type": "text/csv" } });
    clearDirty(k);
  }
}

// Best-effort push right after a save — if the Pi is live, sync the change now
// (no manual Sync needed); if it's off, the change stays flagged for later.
async function autoPush() {
  if (syncCtrl || !booted || !dirtyKeys().length) return;
  try {
    await pushDirty();
    localStorage.setItem("last_sync", Date.now());
    updateFooter();
  } catch (e) { /* Pi off — stays dirty (dot on Sync) */ }
}

/* ── sync cursor (incremental sync, v0.138.0) ─────────────────────────────
   Where the last successful sync got to in the Pi's change journal
   (core/sync_journal.py). Losing it (cleared site data) costs one full
   comparison, never a missed change — the Pi only trusts a cursor from its
   own journal epoch. */

function loadSyncCursor() {
  try {
    const c = JSON.parse(localStorage.getItem("sync_cursor") || "null");
    return (c && typeof c.seq === "number" && c.epoch) ? c : null;
  } catch (e) { return null; }
}
function saveSyncCursor(c) {
  try { localStorage.setItem("sync_cursor", JSON.stringify(c)); } catch (e) {}
}

// Apply what the Pi says changed since the cursor. Same guards as the full
// comparison: a session with an unpushed local note is never overwritten,
// a locally-imported session is never deleted, dotfile sidecars are left
// alone, and a track with an unpushed edit is not clobbered. A session is
// only ever deleted here because the Pi recorded deleting it.
async function applyChanges(ch, logsDir, tracksDir, haveTracks) {
  let added = 0, removed = 0, updated = 0;
  const dirtySessions = new Set(dirtyKeys()
    .filter((k) => k.startsWith("session:")).map((k) => k.slice(8)));
  const stillDirty = new Set(dirtyKeys()
    .filter((k) => k.startsWith("track:")).map((k) => k.slice(6)));
  const local = localImportSet();
  const haveLogs = new Set(await opfsList(logsDir));
  for (const c of (ch.sessions || [])) {
    const f = c.filename;
    if (!f || f.startsWith(".") || dirtySessions.has(f)) continue;
    if (c.op === "delete") {
      if (!haveLogs.has(f) || local.has(f)) continue;
      await opfsDelete(logsDir, f);
      try { pyodide.FS.unlink(`${LOGS}/${f}`); } catch (e) {}
      removed++;
      continue;
    }
    const have = haveLogs.has(f);
    // Often our own push coming back (a note edited here): same content,
    // nothing to fetch. One file hashed, not the archive.
    if (have && c.hash && (await opfsHash(logsDir, f)) === c.hash) continue;
    const csv = await (await pull("/" + f)).text();
    await opfsWrite(logsDir, f, csv);
    pyodide.FS.writeFile(`${LOGS}/${f}`, csv);
    if (have) updated++; else added++;
  }
  // Tracks: the full comparison never deletes a local track, so neither
  // does this — a map is worth keeping even if the Pi let go of it.
  for (const c of (ch.tracks || [])) {
    const f = c.filename;
    if (!f || c.op !== "put" || stillDirty.has(f)) continue;
    const j = await (await pull("/tracks/" + f)).text();
    await opfsWrite(tracksDir, f, j);
    pyodide.FS.writeFile(`${TRACKS}/${f}`, j);
    if (!haveTracks.has(f)) added++;
  }
  return { added, removed, updated };
}

// The full comparison — every sync before v0.138.0, unchanged. Used for the
// first sync on a device, against an older Pi, and whenever the Pi's journal
// says the cursor can't be trusted.
async function fullCompare(logsDir, tracksDir, haveLogs, haveTracks) {
  let added = 0, removed = 0, updated = 0;
    // ?all=1 → the whole archive, not just the Pi's share-window.
    const dirtySessions = new Set(dirtyKeys()
      .filter((k) => k.startsWith("session:")).map((k) => k.slice(8)));
    const idx = await (await pull("/index.json?all=1")).json();
    const piNow = new Set((idx.sessions || []).map((s) => s.filename));
    for (const s of (idx.sessions || [])) {
      const have = haveLogs.has(s.filename);
      if (have) {
        // A local note edit that hasn't reached the Pi yet outranks the Pi's
        // copy — pushDirty ran above, so a session: key still dirty means the
        // push failed. Overwriting here would silently discard what the driver
        // wrote (the same guard the track maps get below).
        if (dirtySessions.has(s.filename)) continue;
        // Already have it — re-pull only if the Pi's copy was edited in place
        // (OCR fix, lap toggled valid/invalid). Compare content hashes; if the
        // Pi gave none or crypto is unavailable, keep the old skip behaviour.
        if (!s.hash) continue;
        const local = await opfsHash(logsDir, s.filename);
        if (local === null || local === s.hash) continue;
      }
      const csv = await (await pull("/" + s.filename)).text();
      await opfsWrite(logsDir, s.filename, csv);
      pyodide.FS.writeFile(`${LOGS}/${s.filename}`, csv);
      if (have) updated++; else added++;
    }

    // Reconcile deletions: a session removed on the Pi (history browser → trash)
    // drops out of ?all=1, so any local session the Pi no longer lists was
    // deleted there and should disappear here too. Guards:
    //  · locally-imported sessions were never on the Pi — never sweep them.
    //  · only reconcile when the Pi reports ≥1 session. An empty index means the
    //    Pi couldn't read logs/ (or is genuinely empty) — either way, don't wipe
    //    the offline mirror off a transient failure; stale rows are harmless.
    if (piNow.size > 0) {
      const local = localImportSet();
      for (const fname of haveLogs) {
        // Dotfiles are sidecars (starred sessions), not sessions — the Pi never
        // lists them, so an unguarded sweep would delete them every sync.
        if (fname.startsWith(".")) continue;
        if (piNow.has(fname) || local.has(fname)) continue;
        await opfsDelete(logsDir, fname);
        try { pyodide.FS.unlink(`${LOGS}/${fname}`); } catch (e) {}
        removed++;
      }
    }
    // Tracks are EDITABLE on the Pi (edges, racing lines, pit lane can be added
    // or re-driven after a first sync), so — unlike immutable sessions — always
    // re-pull the latest and overwrite the local copy. Skip only tracks with a
    // pending local edit (pushDirty ran above, so a track: key that's still dirty
    // means its push failed — don't clobber it with the Pi's older version).
    const stillDirty = new Set(dirtyKeys()
      .filter((k) => k.startsWith("track:")).map((k) => k.slice(6)));
    const tidx = await (await pull("/tracks/index.json")).json();
    for (const t of (tidx.tracks || [])) {
      if (stillDirty.has(t.filename)) continue;
      const j = await (await pull("/tracks/" + t.filename)).text();
      await opfsWrite(tracksDir, t.filename, j);
      pyodide.FS.writeFile(`${TRACKS}/${t.filename}`, j);
      if (!haveTracks.has(t.filename)) added++;   // count only genuinely new tracks
    }

  return { added, removed, updated };
}

async function syncFromPi(auto) {
  if (syncCtrl) return;
  syncCtrl = new AbortController();
  const cancel = $("cancelsync");
  if (!auto && cancel) { cancel.style.display = "block"; cancel.onclick = () => syncCtrl.abort(); }
  if (!auto) { say("On the radio to the pit wall…"); boot.classList.remove("hide"); }
  let added = 0, removed = 0, updated = 0;
  try {
    await pushDirty();          // push local changes first (last-write-wins)
    const logsDir = await opfsDir("logs");
    const tracksDir = await opfsDir("tracks");
    const haveLogs = new Set(await opfsList(logsDir));
    const haveTracks = new Set(await opfsList(tracksDir));

    // Incremental sync (v0.138.0). Ask the Pi what changed since the last
    // cursor; only when it cannot say — an older Pi with no /changes.json,
    // no cursor yet, or a journal that was recreated (`reset`) — fall back to
    // the full comparison below, which is exactly what every sync did before.
    // The cursor is fetched BEFORE the full comparison, so anything that
    // changes on the Pi while it runs carries a later number and is picked
    // up next time rather than lost.
    const cursor = loadSyncCursor();
    let ch = null;
    try {
      // A longer timeout than other calls: the very first request after an
      // upgrade hashes the whole archive once to fill the journal.
      ch = await (await req("/changes.json?since=" + (cursor ? cursor.seq : 0)
        + "&epoch=" + encodeURIComponent(cursor ? cursor.epoch : ""),
        { timeout: 60000 })).json();
    } catch (e) {
      if (e.message === "cancelled") throw e;
      ch = null;                       // older Pi: full comparison
    }
    const n = (ch && !ch.reset && cursor)
      ? await applyChanges(ch, logsDir, tracksDir, haveTracks)
      : await fullCompare(logsDir, tracksDir, haveLogs, haveTracks);
    added += n.added; removed += n.removed; updated += n.updated;
    // Saved only once everything above has landed: a sync that fails half
    // way keeps its old cursor and simply replays — every step is idempotent.
    if (ch && ch.epoch) saveSyncCursor({ epoch: ch.epoch, seq: ch.seq });

    // Wheel crib sheet — the driver's half (flag, slots, starred games,
    // overrides). The
    // manufacturer's table is bundled with the app, so only this travels. It
    // lands in the device's own config, which is what render_wheel reads, so
    // the sheet then works with the Dash switched off like everything else.
    try {
      const wheel = await (await pull("/wheel.json")).text();
      pyodide.globals.set("wheel_json", wheel);
      await pyodide.runPythonAsync(`
import json
from core import config_store
_w = json.loads(wheel_json)
_cfg = config_store.load()
_cfg["show_wheel_settings"] = bool(_w.get("enabled"))
_cfg["wheel"] = _w.get("wheel") or {}
config_store.save(_cfg)
`);
      if (opfsOK) {
        const cfg = pyodide.FS.readFile(`${BUNDLE}/config.json`, { encoding: "utf8" });
        const root = await navigator.storage.getDirectory();
        await opfsWrite(root, "config.json", cfg);
      }
    } catch (e) { /* older Dash, or off — leave the local sheet as it is */ }

    // Driver profile (name / helmet / experience / discipline / goal).
    try {
      const prof = await (await pull("/profile.json")).text();
      pyodide.globals.set("prof_json", prof);
      await pyodide.runPythonAsync(`
import json
from core import config_store
config_store.set_profile(config_store.load(), json.loads(prof_json))
`);
      if (opfsOK) {                       // persist so it survives launches
        const cfg = pyodide.FS.readFile(`${BUNDLE}/config.json`, { encoding: "utf8" });
        const root = await navigator.storage.getDirectory();
        await opfsWrite(root, "config.json", cfg);
      }
    } catch (e) {
      if (e.message === "cancelled") throw e;    // let Cancel abort the whole sync
      console.warn("profile sync failed", e);
    }

    await reindex();
    localStorage.setItem("last_sync", Date.now());
    updateFooter();
    if (removed) console.info(`sync: removed ${removed} session(s) deleted on the Pi`);
    if (updated) console.info(`sync: refreshed ${updated} edited session(s)`);
    if (auto) { render(currentFromHash()); }
    else { boot.classList.add("hide"); navigate("/app/sessions"); }
  } catch (e) {
    if (added) { try { await reindex(); } catch (_) {} }  // keep what was pulled
    if (auto) {
      if (added) render(currentFromHash());   // quiet on auto-sync (Pi just off)
    } else if (e.message === "cancelled") {
      say("Sync cancelled" + (added ? ` · ${added} imported` : ""));
      setTimeout(() => { boot.classList.add("hide"); render(currentFromHash()); }, 2000);
    } else {
      say("Sync failed: " + e.message + " — is your Shfonic Dash on?");
      setTimeout(() => { boot.classList.add("hide"); render(currentFromHash()); }, 2000);
    }
  } finally {
    const cancel = $("cancelsync");
    if (cancel) { cancel.style.display = "none"; cancel.onclick = null; }
    syncCtrl = null;
  }
}

window.addEventListener("popstate", () => render(currentFromHash()));
vclose.addEventListener("click", () => { hideViewer(); history.back(); });
if (backbtn) backbtn.addEventListener("click", () => {
  const cur = currentFromHash();
  if (cur !== "/app") navigate(parentOf(cur));   // up one level, deterministic
});

// Messages from the embedded viewer iframe (map editor / line viewer): Back
// routes through the SPA; a track save is written locally + flagged to push.
window.addEventListener("message", async (e) => {
  if (e.source !== viewer.contentWindow) return;    // only our viewer iframe
  const m = e.data || {};
  if (m.type === "sf-nav") {
    hideViewer();                // overlay closes → the page underneath is still there
  } else if (m.type === "sf-track-save" && m.file && m.map) {
    try {
      const tracksDir = await opfsDir("tracks");
      await opfsWrite(tracksDir, m.file, m.map);
      pyodide.FS.writeFile(`${TRACKS}/${m.file}`, m.map);
      markDirty("track:" + m.file);                 // flag; auto-pushed if Pi live
      autoPush();
    } catch (err) { console.warn("track save failed", err); }
  }
});

/* ── go ───────────────────────────────────────────────────────────────── */

// "Update available" banner — when the Pi is serving a newer build, the service
// worker installs it in the background; this offers a one-tap reload into it (no
// reinstall, no re-sync — OPFS data persists across updates).
function showUpdateBanner() {
  updateAvailable = true;          // skip auto-sync until the user reloads
  if ($("updbar")) return;
  const b = document.createElement("button");
  b.id = "updbar";
  b.textContent = "Update available · tap to reload";
  b.style.cssText =
    "position:fixed;left:0;right:0;bottom:0;z-index:60;border:0;padding:14px;" +
    "font-family:var(--mono);font-size:13px;letter-spacing:.04em;" +
    "background:var(--amber);color:var(--amber-ink);" +
    "padding-bottom:calc(14px + env(safe-area-inset-bottom))";
  b.onclick = () => location.reload();
  document.body.appendChild(b);
}

function watchForUpdates(reg) {
  reg.addEventListener("updatefound", () => {
    const nw = reg.installing;
    if (!nw) return;
    nw.addEventListener("statechange", () => {
      // A new SW finished installing while an old one is in control → newer build.
      if (nw.state === "installed" && navigator.serviceWorker.controller)
        showUpdateBanner();
    });
  });
  // Re-check whenever the app returns to the foreground (Pi likely reachable).
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) reg.update().catch(() => {});
  });
}

// Footer: running build version (from build.json, SW-cached) + last-sync time.
let appVersion = "";
let updateAvailable = false;

function relTime(ts) {
  const s = Math.max(0, (Date.now() - ts) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + "m ago";
  if (s < 86400) return Math.floor(s / 3600) + "h ago";
  return Math.floor(s / 86400) + "d ago";
}
function updateFooter() {
  const el = $("ver");
  if (!el) return;
  const ls = Number(localStorage.getItem("last_sync") || 0);
  const parts = [];
  if (appVersion) parts.push("v" + appVersion);
  if (ls) parts.push("synced " + relTime(ls));
  el.textContent = parts.length ? parts.join(" · ") + " · " : "";
}
fetch("./build.json").then((r) => r.json()).then((b) => {
  appVersion = b.version || "";
  updateFooter();
}).catch(() => {});

async function main() {
  captureKey();
  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("./sw.js")
      .then(watchForUpdates)
      .catch((e) => console.warn("SW registration failed", e));
  }
  try {
    await bootPyodide();
  } catch (e) {
    say("Failed to start: " + e.message);
    console.error(e);
    return;
  }
  boot.classList.add("hide");
  navigate(currentFromHash(), false);
  updateSyncBadge();               // show the dot if edits are waiting to push
  updateFooter();

  // Auto-sync on open — quietly pull the latest (and push any pending edits) when
  // the Pi is reachable. Skipped if a newer build is waiting (reload first), and
  // silent when the Pi is off. The short delay lets the SW update check settle.
  setTimeout(() => { if (!updateAvailable) syncFromPi(true); }, 2500);
}

// Also auto-sync when the installed app returns to the foreground.
document.addEventListener("visibilitychange", () => {
  if (!document.hidden && booted && !updateAvailable) syncFromPi(true);
});

main();
