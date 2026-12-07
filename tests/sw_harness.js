// Loads app/static/sw.js in a fake service-worker scope and reports what it would cache/serve.
// Run by tests/test_pwa.py:  node tests/sw_harness.js
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const ORIGIN = "https://coincide.test";
const store = new Map(); // cache name -> Map(key -> body)
let online = true;
const networkLog = [];

function keyOf(req, ignoreSearch = false) {
  const u = typeof req === "string" ? new URL(req, ORIGIN) : new URL(req.url);
  return ignoreSearch ? u.pathname : u.pathname + u.search;
}
// Stored keys are matched the way the real Cache API does with ignoreSearch.
function find(m, req, opts = {}) {
  if (!opts.ignoreSearch) return m.get(keyOf(req));
  const want = keyOf(req, true);
  for (const [k, v] of m) if (k.split("?")[0] === want) return v;
  return undefined;
}
const caches = {
  async open(name) {
    if (!store.has(name)) store.set(name, new Map());
    const m = store.get(name);
    return {
      async put(req, res) { m.set(keyOf(req), res); },
      async match(req, opts) { return find(m, req, opts); },
    };
  },
  async match(req, opts) {
    for (const m of store.values()) { const hit = find(m, req, opts); if (hit) return hit; }
    return undefined;
  },
  async keys() { return [...store.keys()]; },
  async delete(name) { return store.delete(name); },
};

class FakeResponse {
  constructor(body, ok = true) { this.body = body; this.ok = ok; }
  clone() { return new FakeResponse(this.body, this.ok); }
  static error() { return new FakeResponse("network-error", false); }
}

async function fakeFetch(req) {
  const url = typeof req === "string" ? new URL(req, ORIGIN) : new URL(req.url);
  networkLog.push(url.pathname);
  if (!online) throw new Error("offline");
  return new FakeResponse(`body:${url.pathname}`);
}

const listeners = {};
const sandbox = {
  self: {
    location: { origin: ORIGIN },
    addEventListener: (type, fn) => { listeners[type] = fn; },
    skipWaiting: async () => {},
    clients: { claim: async () => {} },
  },
  caches, fetch: fakeFetch, Response: FakeResponse, URL, Promise, console,
};
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "app", "static", "sw.js"), "utf8"), sandbox);

async function dispatchFetch(urlPath, { method = "GET", mode = "cors" } = {}) {
  let responded = null;
  const event = {
    request: { url: ORIGIN + urlPath, method, mode },
    respondWith: (p) => { responded = Promise.resolve(p); },
  };
  listeners.fetch(event);
  return responded ? await responded : null; // null = SW did not intercept (browser goes to network)
}

(async () => {
  const out = {};
  let installWait;
  listeners.install({ waitUntil: (p) => { installWait = p; } });
  await installWait;
  let activateWait;
  listeners.activate({ waitUntil: (p) => { activateWait = p; } });
  await activateWait;

  const results = {};
  // 1. API requests are never intercepted, online or offline.
  results.api_get_online = (await dispatchFetch("/api/trips/abc/cards")) === null;
  results.api_matches_online = (await dispatchFetch("/api/trips/abc/matches")) === null;
  online = false;
  results.api_get_offline = (await dispatchFetch("/api/trips/abc/cards")) === null;
  online = true;
  results.post_ignored = (await dispatchFetch("/api/trips", { method: "POST" })) === null;
  results.cross_origin_ignored = await (async () => {
    let responded = false;
    listeners.fetch({ request: { url: "https://images.example.org/p.jpg", method: "GET", mode: "no-cors" }, respondWith: () => { responded = true; } });
    return !responded;
  })();

  // 2. Visiting pages and static files while online, then check nothing sensitive got stored.
  await dispatchFetch("/t/SECRETSHARETOKEN", { mode: "navigate" });
  await dispatchFetch("/t/SECRETSHARETOKEN/matches", { mode: "navigate" });
  const cachedKeys = [...store.values()].flatMap((m) => [...m.keys()]);
  results.cached_keys = cachedKeys;
  results.no_api_in_cache = cachedKeys.every((k) => !k.startsWith("/api/"));
  results.no_share_token_in_cache = cachedKeys.every((k) => !k.includes("SECRETSHARETOKEN"));
  const stored = [...store.values()].flatMap((m) => [...m.values()].map((r) => r.body));
  results.no_api_bodies = stored.every((b) => !String(b).includes("/api/"));

  // 3. Offline: a trip page falls back to the cached shell; static files fall back to cache.
  online = false;
  const nav = await dispatchFetch("/t/SECRETSHARETOKEN", { mode: "navigate" });
  results.offline_navigation_gets_shell = !!nav && nav.body === "body:/";
  const js = await dispatchFetch("/static/app.js?v=4"); // versioned URL, only the precached copy exists
  results.offline_static_from_cache = !!js && js.body === "body:/static/app.js";
  const uncached = await dispatchFetch("/static/never-seen.css");
  results.offline_uncached_static_errors = !!uncached && uncached.ok === false;
  online = true;

  // 4. The precache never asked for API URLs.
  results.install_never_fetched_api = networkLog.every((p) => !p.startsWith("/api/"));
  console.log(JSON.stringify(results));
})().catch((e) => { console.error(e); process.exit(1); });
