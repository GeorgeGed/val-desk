// VAL Board: the page. Reads the "VAL Desk" connector (board_get for the feed, health and photos,
// board_post for George's marks), makes links through "Quote Desk Links", saves files through
// downloads. Pure logic lives in core.js (window.VD).
(() => {
  "use strict";
  const VD = window.VD;
  const DESK = "VAL Desk";
  const LINKS = "Quote Desk Links";
  const PAGE = 40;
  const NO_CACHE = { cache: false };
  const THUMB_CACHE = { cache: { staleTime: 6 * 3600e3, gcTime: 6 * 3600e3 } };
  const FALLBACK_CHOICES = [
    { kind: "roster", cta: "Predict roster moves:",
      destination: "https://polymarket.com/esports/valorant/props", label: "Roster moves (VALORANT props page)" },
    // @PolymarketVAL is a VALORANT account: never CS2.
    { kind: "general", cta: "Trade on everything VALORANT:",
      destination: "https://polymarket.com/esports/valorant", label: "Everything VALORANT (VALORANT page)" },
  ];
  // Which desk lanes (the engine's health rows) feed each tab.
  const LANE_HEALTH = {
    news: ["x_fast", "x_full", "rss", "triage", "drafts", "key_twitterapi_key", "key_anthropic_api_key"],
    results: ["results"], stats: ["stats"], clips: ["clips"], quotes: ["quotes"],
  };
  const SOURCE_KIND = { twitch: "Twitch", podcast: "YouTube", youtube: "YouTube", rss: "RSS", web: "Web", vlr: "vlr.gg" };

  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g,
    (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch { /* conveniences only */ } },
  };
  const hashLane = () => {
    const h = decodeURIComponent(location.hash.slice(1)).toLowerCase();
    return VD.LANE_KEYS.includes(h) ? h : "";
  };

  // ── state ───────────────────────────────────────────────────────────────
  // The sort per tab (Clips: Most viewed | Latest, ROUND2 contract 3) and the card width.
  const SORTS = {
    clips: [["views", "Most viewed"], ["event", "Latest"]],
    other: [["event", "Latest"], ["arrived", "Arrived"]],
  };
  const sortChoices = (lane) => SORTS[lane] || SORTS.other;
  const OLD_SIZE = { 300: "narrow", 340: "medium", 460: "wide", 99999: "one" };   // round 1 kept pixels
  const UI = (() => {
    const v2 = store.get("vd-ui-v2", null);
    if (v2 && typeof v2 === "object") return v2;
    const v1 = store.get("vd-ui-v1", {}) || {};
    const sorts = {};
    if (v1.sort === "arrived") for (const k of VD.LANE_KEYS) if (k !== "clips") sorts[k] = "arrived";
    return { sorts, size: OLD_SIZE[v1.size] || "medium" };
  })();
  const S = {
    lane: hashLane() || "news",
    show: "todo",
    sorts: Object.fromEntries(VD.LANE_KEYS.map((k) => {
      const ok = sortChoices(k).map((c) => c[0]);
      const v = UI.sorts && UI.sorts[k];
      return [k, ok.includes(v) ? v : ok[0]];
    })),
    size: VD.DENSITY_KEYS.includes(UI.size) ? UI.size : "medium",
    q: "",
    pages: {},
    gate: "connecting",          // connecting | ready | none
    gateMsg: "",
    // One feed per tab, so a day of quotes cannot push the news out of the desk's size budget.
    // drafts stays null until that tab's feed answers.
    feeds: Object.fromEntries(VD.LANE_KEYS.map((k) => [k,
      { drafts: null, at: 0, err: null, note: "", trimmed: 0, split: false, days: 2 }])),
    drafts: null,                // every tab's drafts in one list (VD.mergeLanes)
    health: null, healthAt: 0, healthErr: "", healthOpen: false,
    seenIds: store.get("vd-seenids-v1", {}) || {},   // tab -> draft ids its polls have shown
    newAt: loadNew(),                                // draft id -> when a poll brought it (the NEW chip)
    local: loadLocal(),
    linkUI: new Map(),
    editing: new Set(),
    busy: new Map(),
    noImg64: false,
    marksOff: false,
  };
  let mcp = null;
  const sortOf = (lane) => S.sorts[lane || S.lane];
  const saveUI = () => store.set("vd-ui-v2", { sorts: S.sorts, size: S.size });

  function loadNew() {
    const raw = store.get("vd-new-v1", {}) || {};
    const out = new Map();
    const cutoff = Date.now() - VD.NEW_MS;
    for (const [k, v] of Object.entries(raw)) if (Number(v) > cutoff) out.set(Number(k), Number(v));
    return out;
  }
  function loadLocal() {
    const raw = store.get("vd-local-v1", {}) || {};
    const out = new Map();
    const cutoff = Date.now() - 21 * 864e5;
    for (const [k, v] of Object.entries(raw)) {
      if (v && typeof v === "object" && (Number(v.t) || 0) > cutoff) out.set(Number(k), v);
    }
    return out;
  }
  function touchLocal(id, patch) {
    const cur = { ...(S.local.get(id) || {}) };
    for (const [k, v] of Object.entries(patch)) { if (v === undefined) delete cur[k]; else cur[k] = v; }
    cur.t = Date.now();
    S.local.set(id, cur);
    store.set("vd-local-v1", Object.fromEntries(S.local));
  }

  const feedOf = (lane) => S.feeds[lane || S.lane];
  const feedInput = (lane) => ({ path: "/board/feed", query: VD.feedQuery(lane, feedOf(lane).days) });
  const daysText = () => (feedOf().days === 1 ? "24 hours" : feedOf().days + " days");
  const HEALTH_IN = { path: "/board/health" };

  // ── connector helpers ───────────────────────────────────────────────────
  function payloadOf(res) {
    if (!res) return null;
    if (res.payload && typeof res.payload === "object") return res.payload;
    for (const b of res.content || []) {
      if (b && b.type === "text") { try { return JSON.parse(b.text); } catch { /* next */ } }
    }
    return res.payload == null ? null : res.payload;
  }
  // A read is retried once, only when the platform says it may be.
  async function read(fn) {
    try { return await fn(); }
    catch (e) {
      if (!(e && e.retryable)) throw e;
      await sleep(Math.min(60000, Number(e.retryAfterMs) || 600 + Math.random() * 900));
      return fn();
    }
  }
  const deskGet = (path, query, opts) =>
    read(() => mcp.callTool(DESK, "board_get", { path, query: query || {} }, opts)).then(payloadOf);

  const CONNECT_FIX = {
    needs_reauth: (s) => `Reconnect "${s}" in claude.ai Settings → Connectors.`,
    server_not_connected: (s) => `"${s}" isn't connected. Check claude.ai Settings → Connectors.`,
    selection_required: (s) => `You have more than one "${s}" connector. Choose one when claude.ai asks.`,
    not_in_manifest: (s) => `This page isn't allowed to use "${s}". Turn it on in the page's Permissions menu.`,
    blocked_by_policy: (s) => `"${s}" is unavailable for this page.`,
    server_not_found: (s) => `"${s}" no longer exists. Add it again in claude.ai Settings → Connectors.`,
    approval_required: (s) => `claude.ai needs your OK before this page uses "${s}".`,
    not_granted: () => "This view can't use connectors. Open the board on claude.ai.",
    capability_disabled: () => "This view can't use connectors. Open the board on claude.ai.",
    capability_removed: () => "This view can't use connectors. Open the board on claude.ai.",
  };
  const DENIALS = new Set(["needs_reauth", "server_not_connected", "selection_required", "not_in_manifest",
    "blocked_by_policy", "server_not_found", "approval_required"]);
  const NO_MCP = new Set(["not_granted", "capability_disabled", "capability_removed"]);

  function toolText(e) {
    return ((e && e.result && e.result.content) || []).map((b) => (b && b.text) || "").join(" ").trim()
      || (e && e.message) || "";
  }
  function readError(e, server) {
    const code = (e && e.code) || "upstream_error";
    if (CONNECT_FIX[code]) return CONNECT_FIX[code](server);
    if (code === "tool_error") return `${server} reported an error: ${toolText(e) || "no details"}`;
    if (code === "response_too_large") return `The answer was too large for the page${e.message ? ` (${e.message})` : ""}.`;
    if (code === "bad_request" || code === "transform_error") return `The page asked ${server} wrongly (${code}). This is a bug in the page.`;
    if (code === "held_export") return e.message || "Connectors cannot run on this copy of the board.";
    return `${server} did not answer. Try again in a moment.`;
  }

  // ── boot ────────────────────────────────────────────────────────────────
  const unFeeds = {};          // lane -> {every, stop}
  let unHealth = null;
  async function boot() {
    draw();
    let ns = null;
    try {
      ns = window.claude && typeof window.claude.use === "function" ? await window.claude.use("mcp") : null;
    } catch { ns = null; }
    mcp = ns;
    S.gate = ns ? "ready" : "none";
    if (ns) { watchFeeds(); watchHealth(); }
    render();
  }
  // The tab on screen refreshes every 45 s and the others every 90 s; opening a tab re-watches it,
  // which refreshes it when its copy is older than 20 s.
  const feedEvery = (lane) => (lane === S.lane ? 45000 : 90000);
  function watchFeed(lane) {
    const cur = unFeeds[lane];
    if (cur) { try { cur.stop(); } catch { /* gone */ } }
    const every = feedEvery(lane);
    unFeeds[lane] = { every, stop: mcp.watchTool(DESK, "board_get", feedInput(lane), (ev) => onFeed(lane, ev),
      { refetchInterval: every, cache: { staleTime: 20000, gcTime: 600000 } }) };
  }
  function watchFeeds() { for (const k of VD.LANE_KEYS) watchFeed(k); }
  function retune() {
    if (!mcp || S.gate !== "ready") return;
    for (const k of VD.LANE_KEYS) if (unFeeds[k] && unFeeds[k].every !== feedEvery(k)) watchFeed(k);
  }
  function watchHealth() {
    if (unHealth) { try { unHealth(); } catch { /* gone */ } }
    unHealth = mcp.watchTool(DESK, "board_get", HEALTH_IN, onHealth,
      { refetchInterval: 60000, cache: { staleTime: 30000, gcTime: 600000 } });
  }
  function takeFeed(lane, result) {
    const f = feedOf(lane);
    const p = payloadOf(result);
    if (!p || typeof p !== "object" || Array.isArray(p)) {
      f.err = { code: "bad_payload", msg: "The desk sent something the page cannot read." };
      return;
    }
    if (p.error) { f.err = { code: "desk_error", msg: "The desk said: " + String(p.error) }; return; }
    const got = VD.laneFeed(p, lane);
    noteArrivals(lane, got.drafts);
    Object.assign(f, got);
    f.at = (result.cache && result.cache.storedAt) || VD.ts(p.at) || Date.now();
    f.err = null;
    S.drafts = VD.mergeLanes(S.feeds);
  }
  function onFeed(lane, ev) {
    if (ev.type === "data") { takeFeed(lane, ev.result); return render(); }
    const f = feedOf(lane);
    const e = ev.error || {};
    const code = e.code || "upstream_error";
    if (code === "response_too_large" && f.days > 1) {
      f.days = 1;
      f.note = `Two days of ${VD.laneInfo(lane).label.toLowerCase()} were too large to pass to the page, `
        + "so this tab shows the last 24 hours.";
      watchFeed(lane);
      return render();
    }
    if (NO_MCP.has(code) || (code === "held_export")) {
      S.gate = "none"; S.gateMsg = code === "held_export" ? e.message || "" : "";
      return render();
    }
    if (DENIALS.has(code)) { f.drafts = null; S.drafts = VD.mergeLanes(S.feeds); }
    f.err = { code, msg: readError(e, DESK), at: Date.now() };
    render();
  }
  function onHealth(ev) {
    if (ev.type === "data") {
      const p = payloadOf(ev.result);
      if (p && typeof p === "object" && !p.error) {
        S.health = p;
        S.healthAt = (ev.result.cache && ev.result.cache.storedAt) || Date.now();
        S.healthErr = "";
      } else S.healthErr = p && p.error ? String(p.error) : "unreadable";
    } else {
      const code = (ev.error && ev.error.code) || "upstream_error";
      S.healthErr = code;
      if (DENIALS.has(code)) S.health = null;
    }
    render();
  }
  // A watch never asks for approval; this click makes the one call that can.
  async function allowDesk(btn) {
    btn.disabled = true; btn.textContent = "Asking";
    try {
      const res = await mcp.callTool(DESK, "board_get", feedInput(S.lane));
      takeFeed(S.lane, res);
      watchFeeds(); watchHealth();
    } catch (e) {
      feedOf().err = { code: (e && e.code) || "upstream_error", msg: readError(e, DESK), at: Date.now() };
    }
    render();
  }
  function refreshFeed(lane) {
    if (!mcp || typeof mcp.invalidate !== "function") return;
    for (const k of lane ? [lane] : VD.LANE_KEYS) mcp.invalidate(DESK, "board_get", feedInput(k)).catch(() => {});
  }
  // A draft the desk just sent back (after a mark or an action) replaces its copy in its tab's feed.
  function upsert(draft) {
    if (!draft || draft.id == null) return;
    const lane = VD.laneOf(draft);
    for (const k of VD.LANE_KEYS) {
      const list = S.feeds[k].drafts;
      if (!list) continue;
      const i = list.findIndex((d) => Number(d.id) === Number(draft.id));
      if (k === lane) { if (i >= 0) list[i] = draft; else list.unshift(draft); }
      else if (i >= 0) list.splice(i, 1);
    }
    S.drafts = VD.mergeLanes(S.feeds);
  }

  // ── NEW: what arrived since the last poll ──────────────────────────────
  // A draft a tab's poll shows for the first time, still to post, gets the NEW chip for 10 minutes and
  // sits on top of the time sorts meanwhile (VD.sortModels). The ids each tab has shown are kept in this
  // browser, so what came in while the board was closed is new on the next visit.
  function noteArrivals(lane, drafts) {
    const prev = Array.isArray(S.seenIds[lane]) ? new Set(S.seenIds[lane]) : null;
    const now = Date.now();
    for (const id of VD.arrivals(drafts, prev)) if (!S.newAt.has(id)) S.newAt.set(id, now);
    S.seenIds[lane] = VD.remember(S.seenIds[lane], drafts);
    for (const [id, at] of S.newAt) if (now - at > VD.NEW_MS) S.newAt.delete(id);
    store.set("vd-seenids-v1", S.seenIds);
    store.set("vd-new-v1", Object.fromEntries(S.newAt));
  }

  // ── photos: thumbs in the grid, full size for the lightbox and saves ───
  // One queue for every small image the page asks the desk for (card thumbs, the photo options' thumbs), at
  // most 3 at a time; the options of an open panel go first.
  const IMG = new Map();       // "id:slot:v:size" or "opt:<key>" -> {state, url, blob, reason, bytes}
  const queue = [];            // [{key, go}]
  let active = 0;
  const b64Blob = (b64, mime) => {
    const bin = atob(b64);
    const out = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
    return new Blob([out], { type: mime || "image/jpeg" });
  };
  // One image as JSON (/board/img64 and /board/opt64 answer alike): {blob} | {missing, reason, gone, kept} |
  // {unknown}. gone: the desk says it can never show; kept: the answer came from the platform's cache, not the desk.
  async function img64(path, q, cache) {
    const ask = (part) => read(() => mcp.callTool(DESK, "board_get", { path, query: { ...q, part: String(part) } }, cache));
    const res = await ask(0);
    const first = payloadOf(res);
    if (first && first.error && /^unknown (image )?path/i.test(first.error)) return { unknown: true };
    if (!first) throw { code: "no_image", message: "No photo came back." };
    if (first.missing) return { missing: true, reason: String(first.reason || "No photo yet."), gone: first.gone === true, kept: !!(res && res.cache) };
    if (first.error) throw { code: "desk_error", message: String(first.error) };
    const parts = [first];
    for (let i = 1; i < (Number(first.parts) || 1); i++) parts.push(payloadOf(await ask(i)));
    const { mime, base64 } = VD.joinParts(parts);
    return { blob: b64Blob(base64, mime) };
  }
  async function fetchPhoto(id, slot, v, size) {
    const thumb = size === "thumb";
    if (!S.noImg64) {
      const got = await img64(`/board/img64/${id}/${slot}`, thumb ? { s: "thumb", v } : { v }, thumb ? THUMB_CACHE : NO_CACHE);
      if (got.unknown) S.noImg64 = true;
      else return got;
    }
    // An engine without /board/img64: MCP image content from board_image.
    const res = await read(() => mcp.callTool(DESK, "board_image",
      { path: `/board/img/${id}/${slot}`, query: thumb ? { s: "thumb", v } : { v } }, thumb ? THUMB_CACHE : NO_CACHE));
    const block = (res.content || []).find((b) => b && b.type === "image" && typeof b.data === "string");
    if (block) return { blob: b64Blob(block.data, block.mimeType) };
    const p = payloadOf(res);
    if (p && p.missing) return { missing: true, reason: String(p.reason || "No photo yet.") };
    throw { code: "no_image", message: "No photo came back." };
  }
  function photoError(e) {
    if (e instanceof Error) return e.message;
    const code = (e && e.code) || "upstream_error";
    if (DENIALS.has(code) || NO_MCP.has(code)) return readError(e, DESK);
    if (code === "desk_error" || code === "no_image") return e.message;
    return code === "server_unavailable" || code === "upstream_error" ? "The desk did not answer." : readError(e, DESK);
  }
  // A cached image fetch: the entry under `key` in IMG, filled once by `fetcher` ({blob} | {missing, reason, gone}).
  function cached(key, fetcher) {
    let e = IMG.get(key);
    if (e && (e.state === "ok" || e.state === "missing" || e.state === "gone")) return Promise.resolve(e);
    if (e && e.p) return e.p;
    e = { state: "loading" };
    IMG.set(key, e);
    e.p = fetcher().then((r) => {
      if (r.missing && r.gone) Object.assign(e, { state: "gone", reason: r.reason });
      else if (r.missing || r.unknown) Object.assign(e, { state: "missing", reason: r.reason || "No preview." });
      else Object.assign(e, { state: "ok", blob: r.blob, url: URL.createObjectURL(r.blob), bytes: r.blob.size });
      return e;
    }, (err) => {
      Object.assign(e, { state: "error", reason: photoError(err) });
      return e;
    }).finally(() => { e.p = null; paintKey(key); });
    return e.p;
  }
  const getPhoto = (id, slot, v, size) => cached(`${id}:${slot}:${v}:${size}`, () => fetchPhoto(id, slot, v, size));
  // A photo option's thumb (ROUND3 contract 3): /board/opt64/<key>?s=thumb, the /board/img64 shape. The desk makes
  // a thumb the first time it is asked (engine desk/previews.py) and says {missing} until it has one: the open panel
  // asks again (optSettled), and never takes a "missing" from the platform's cache, which keeps every answer that is
  // not an error for 6 hours (George, 18 Dec 2026, #520: "NO PREVIEW" on every alternative). {missing, gone}: that
  // photo can never show, and its tile leaves the panel.
  const OPT_FRESH = { cache: { ...THUMB_CACHE.cache, refresh: true } };
  async function fetchOpt(key, fresh) {
    const path = VD.optPath(key), q = { s: "thumb" };
    let got = await img64(path, q, fresh ? OPT_FRESH : THUMB_CACHE);
    // A "missing" the platform kept from an earlier ask: the desk is asked past it (this also clears the tiles
    // stuck on "No preview" since 18 Dec 2026).
    if (got.missing && !got.gone && got.kept) got = await img64(path, q, OPT_FRESH);
    if (got.missing && !got.gone) forget(path, q);
    return got;
  }
  // Drops the platform's copy of one image answer, so the next ask reaches the desk (a shell without invalidate
  // has the retry's refresh do the same).
  function forget(path, q) {
    try {
      if (mcp && typeof mcp.invalidate === "function")
        Promise.resolve(mcp.invalidate(DESK, "board_get", { path, query: { ...q, part: "0" } })).catch(() => {});
    } catch { /* an older shell */ }
  }
  const getOpt = (key, fresh) => cached("opt:" + key, () => fetchOpt(key, fresh)).then((e) => { optSettled(key, e); return e; });
  const askOpt = (key, fresh) => { IMG.delete("opt:" + key); want("opt:" + key, () => getOpt(key, fresh), true); };
  // Waits between the open panel's asks for a thumb the desk has not made yet; after the last, its tile goes.
  const OPT_WAIT = [3000, 6000, 12000, 25000, 50000];
  const optOpen = (key) => PP.state === "ready" && !ppEl().hidden
    && !!ppEl().querySelector(`.ppthumb[data-opt="${CSS.escape(key)}"]`);
  function optSettled(key, e) {
    if (IMG.get("opt:" + key) !== e || !optOpen(key)) return;     // asked again meanwhile, or not on show
    if (e.state === "gone") { drawPanel(); return; }
    if (e.state !== "missing") return;
    const n = PP.tries.get(key) || 0;
    if (n >= OPT_WAIT.length) { PP.gaveUp.add(key); drawPanel(); return; }
    PP.tries.set(key, n + 1);
    clearTimeout(PP.timers.get(key));
    PP.timers.set(key, setTimeout(() => { PP.timers.delete(key); if (optOpen(key)) askOpt(key, true); }, OPT_WAIT[n]));
  }
  function resetOptAsks() {
    for (const t of PP.timers.values()) clearTimeout(t);
    PP.timers.clear(); PP.tries.clear(); PP.gaveUp.clear();
  }
  // An option still being made paints as loading, never "No preview" (it leaves the panel if it never comes).
  const paintOpt = (box, e) => paintBox(box, e && e.state === "missing" ? { state: "loading" } : e, "No preview");
  // Puts a fetch in the queue (first: ahead of the rest, for the panel George is looking at).
  function want(key, go, first) {
    const e = IMG.get(key);
    if (e && e.state !== "error" && e.state !== "queued") return;
    const at = queue.findIndex((j) => j.key === key);
    if (at >= 0) { if (first && at > 0) queue.unshift(...queue.splice(at, 1)); return; }
    IMG.set(key, { state: "queued" });
    if (first) queue.unshift({ key, go }); else queue.push({ key, go });
    paintKey(key);
    pump();
  }
  function wantThumb(btn, first) {
    const [id, slot, v] = btn.dataset.img.split(":");
    want(btn.dataset.img + ":thumb", () => getPhoto(id, slot, v, "thumb"), first);
  }
  function pump() {
    while (active < 3 && queue.length) {
      const job = queue.shift();
      IMG.delete(job.key);
      active++;
      job.go().finally(() => { active--; pump(); });
      paintKey(job.key);
    }
  }
  // Short words for a slot or a save (never "on its way": ROUND3 contract 2).
  const shortReason = (r) => VD.slotNote(r);
  // Paints one image box from its IMG entry: a card's photo (.shot), a panel photo (.ppshot) or an option (.ppthumb).
  function paintBox(box, e, quiet) {
    const state = !e || e.state === "queued" ? "loading" : e.state;
    box.dataset.state = state;
    const ph = box.querySelector(".ph");
    let img = box.querySelector("img");
    if (state === "ok") {
      if (!img) { img = document.createElement("img"); img.alt = ""; img.decoding = "async"; box.prepend(img); }
      if (img.getAttribute("src") !== e.url) img.src = e.url;
      if (ph) ph.hidden = true;
    } else {
      if (img) img.remove();
      if (ph) {
        ph.hidden = false;
        ph.textContent = state === "missing" ? quiet : state === "error" ? "Did not load · retry" : "";
      }
    }
  }
  function paintShot(btn) {
    const none = btn.dataset.none;
    const e = none ? { state: "missing", reason: none } : IMG.get(btn.dataset.img + ":thumb");
    // A slot with no bytes is a quiet placeholder that opens the photo options (a clip has no options).
    paintBox(btn, e, btn.dataset.clip ? "No poster yet" : "Choose a photo");
    const state = btn.dataset.state;
    if (state === "missing" && !btn.dataset.clip) btn.title = "No photo in this slot. Click to choose one.";
    else if (state === "error") btn.title = (e && e.reason) || "Did not load";
    else btn.removeAttribute("title");
  }
  function paintKey(key) {
    if (key.startsWith("opt:")) {
      const k = key.slice(4);
      for (const box of document.querySelectorAll(`.ppthumb[data-opt="${CSS.escape(k)}"]`)) paintOpt(box, IMG.get(key));
      return;
    }
    if (!key.endsWith(":thumb")) return;
    const base = key.replace(/:thumb$/, "");
    for (const btn of document.querySelectorAll(`.shot[data-img="${CSS.escape(base)}"]`)) paintShot(btn);
    for (const box of document.querySelectorAll(`.ppshot[data-img="${CSS.escape(base)}"]`)) paintBox(box, IMG.get(key), "No photo in this slot");
  }
  const io = "IntersectionObserver" in window
    ? new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        io.unobserve(en.target);
        wantThumb(en.target);
      }
    }, { rootMargin: "600px 0px" })
    : null;
  function hydrate(el) {
    for (const btn of el.querySelectorAll(".shot[data-img]")) {
      paintShot(btn);
      if (btn.dataset.none) continue;
      const e = IMG.get(btn.dataset.img + ":thumb");
      if (e && (e.state === "ok" || e.state === "missing" || e.state === "loading")) continue;
      if (io) io.observe(btn); else wantThumb(btn);
    }
  }

  // ── clips: /board/video/<id>?part=N, base64 parts joined into one file ─
  const VIDEO = new Map();     // id -> Promise<{blob, mime} | {reason}>
  async function fetchVideo(id, progress) {
    const path = `/board/video/${id}`;
    const ask = (part) => deskGet(path, { part: String(part) }, NO_CACHE);
    let first = await ask(0);
    // Parts may be counted from 1: a refusal of part 0 asks for part 1.
    if (first && first.error && !/^unknown path/i.test(first.error)) {
      const alt = await ask(1);
      if (alt && !alt.error) first = alt;
    }
    if (!first) return { reason: "No clip came back." };
    if (first.error) {
      return { reason: /^unknown path/i.test(first.error) ? "Clips are not on the desk yet." : String(first.error) };
    }
    if (first.missing) return { reason: String(first.reason || "No clip yet.") };
    if (typeof first.data !== "string") return { reason: "The desk sent the clip in a form the page cannot read." };
    const base = Number.isInteger(first.part) ? first.part : 0;
    const n = Math.max(1, Number(first.parts) || 1);
    const parts = [first];
    for (let i = 1; i < n; i++) {
      if (progress) progress(i + 1, n);
      const p = await ask(base + i);
      if (!p || p.error || typeof p.data !== "string") return { reason: (p && p.error) || `Part ${i + 1} of ${n} did not come.` };
      parts.push(p);
    }
    const { mime, base64 } = VD.joinParts(parts);
    return { blob: b64Blob(base64, mime || "video/mp4"), mime: mime || "video/mp4" };
  }
  function getVideo(id, progress) {
    if (!VIDEO.has(id)) {
      const p = fetchVideo(id, progress).catch((e) => ({ reason: photoError(e) }));
      VIDEO.set(id, p);
      p.then((r) => { if (!r.blob) VIDEO.delete(id); });
    }
    return VIDEO.get(id);
  }

  // ── downloads ───────────────────────────────────────────────────────────
  let dl = null, dlTried = false;
  async function downloadsApi() {
    if (!dlTried) {
      dlTried = true;
      try { dl = window.claude && window.claude.use ? await window.claude.use("downloads") : null; } catch { dl = null; }
    }
    return dl;
  }
  // One undecided prompt at a time: saves run one after another, and "rate_limited"
  // means the last prompt was still closing.
  async function saveBlob(api, filename, data) {
    for (let attempt = 0; attempt < 5; attempt++) {
      try { await api.save({ filename, data }); return "saved"; }
      catch (e) {
        const code = (e && e.code) || "unavailable";
        if (code === "rate_limited" && attempt < 4) { await sleep(700 + attempt * 400); continue; }
        return code;
      }
    }
    return "rate_limited";
  }
  const SAVE_WHY = {
    declined: "declined", too_large: "too large to save", host_unavailable: "this app cannot save files, open the board in a browser",
    rejected_extension: "that file type cannot be saved here", extension_not_enabled: "that file type cannot be saved here",
    rate_limited: "another save prompt was open", bad_request: "the page sent a bad file (a bug)",
  };
  const saveWhy = (code) => SAVE_WHY[code] || "saving is not available here";

  async function savePhotos(m, label) {
    const api = await downloadsApi();
    if (!api) return "photos need the download permission";
    if (!m.hasImages) return "no photos on this card yet";
    label("Loading");
    const got = await Promise.all([1, 2].map((s) => getPhoto(m.id, s, m.v, "full")));
    const good = got.map((e, i) => ({ e, slot: i + 1 })).filter((x) => x.e.state === "ok");
    if (!good.length) return "photos could not be fetched: " + shortReason(got[0].reason).toLowerCase();
    let saved = 0, why = "";
    for (const { e, slot } of good) {
      label(`Saving ${saved + 1} of ${good.length}`);
      const r = await saveBlob(api, VD.photoName(m, slot), e.blob);
      if (r !== "saved") { why = saveWhy(r); break; }
      saved++;
    }
    const miss = got.findIndex((e) => e.state !== "ok");
    const note = miss >= 0 ? ` (photo ${miss + 1}: ${shortReason(got[miss].reason).toLowerCase()})` : "";
    if (saved === good.length) return `${saved} photo${saved === 1 ? "" : "s"} saved${note}`;
    return `${saved} of ${good.length} photos saved (${why})`;
  }
  async function saveVideo(m, label) {
    const api = await downloadsApi();
    if (!api) return "the clip needs the download permission";
    label("Getting clip");
    const v = await getVideo(m.id, (i, n) => label(`Clip ${i} of ${n}`));
    if (!v.blob) return v.reason;
    label("Saving clip");
    const r = await saveBlob(api, VD.videoName(m, v.mime), v.blob);
    return r === "saved" ? `clip saved (${Math.round(v.blob.size / 1024)} KB)` : `clip not saved (${saveWhy(r)})`;
  }

  // ── copy ────────────────────────────────────────────────────────────────
  const liveQuote = (id) => document.querySelector(`.quote[data-q="${id}"]`);
  function selectText(id) {
    const q = liveQuote(id);
    if (!q) return;
    const r = document.createRange();
    r.selectNodeContents(q);
    const s = getSelection();
    s.removeAllRanges();
    s.addRange(r);
  }
  async function copyText(m) {
    const q = liveQuote(m.id);
    const text = q && S.editing.has(m.id) ? q.innerText.replace(/\s+$/, "") : m.text;
    try { await navigator.clipboard.writeText(text); }
    catch { selectText(m.id); return false; }
    touchLocal(m.id, { copiedAt: new Date().toISOString() });
    DK.copied = { id: m.id, at: Date.now() };     // he is off to X with it: the deck holds still
    return true;
  }
  // The desk keeps George's marks too (copied, link) so another device sees them. Best effort:
  // after one refusal the marks stay in this browser and the page stops asking.
  async function mark(id, body) {
    if (!mcp || S.marksOff) return;
    try {
      const res = await mcp.callTool(DESK, "board_post", { path: `/board/draft/${id}`, body }, NO_CACHE);
      const p = payloadOf(res);
      if (p && p.draft) { upsert(p.draft); render(); }
    } catch (e) {
      if (DENIALS.has(e && e.code) || NO_MCP.has(e && e.code)) S.marksOff = true;
    }
  }

  // ── links (Quote Desk Links: suggest_market, then mint_link after a yes) ─
  const validChoice = (ch) => ch && typeof ch.cta === "string" && ch.cta.trim() && VD.safeUrl(ch.destination);
  function withFallbacks(choices) {
    const out = choices.slice();
    for (const f of FALLBACK_CHOICES) if (!out.some((c) => c.kind === f.kind || c.destination === f.destination)) out.push(f);
    return out;
  }
  function linkError(e, writing) {
    const code = (e && e.code) || "upstream_error";
    if (CONNECT_FIX[code]) return { msg: CONNECT_FIX[code](LINKS), blocked: code !== "approval_required" };
    if (code === "tool_error") return { msg: "The link service said no: " + (toolText(e) || "unknown error") };
    if (code === "desk_error") return { msg: e.message };
    return { msg: writing
      ? "The link service did not answer, so the link may have been made anyway. Check PolyLinks before making another."
      : "The link service did not answer. Try again in a moment." };
  }
  async function openLink(m) {
    const cur = S.linkUI.get(m.id);
    if (cur && (cur.status === "loading" || cur.status === "minting")) return;
    if (cur && cur.status === "choose") { S.linkUI.set(m.id, { status: "closed", cached: cur.cached }); return render(); }
    if (cur && cur.cached) { S.linkUI.set(m.id, { ...cur.cached, status: "choose", cached: cur.cached }); return render(); }
    S.linkUI.set(m.id, { status: "loading" });
    render();
    let ui;
    if (!mcp) {
      ui = { status: "choose", choices: FALLBACK_CHOICES, pick: 1, blocked: true,
        err: "Links need claude.ai's connector access, which this view does not have." };
    } else {
      try {
        const res = await mcp.callTool(LINKS, "suggest_market", { text: VD.withoutLink(m.text) }, NO_CACHE);
        const p = payloadOf(res) || {};
        const choices = withFallbacks(Array.isArray(p.choices) ? p.choices.filter(validChoice) : []);
        const pick = Number.isInteger(p.pick) && choices[p.pick] ? p.pick : choices.length - 1;
        ui = { status: "choose", choices, pick, suggested: pick, why: String(p.why || "") };
      } catch (e) {
        const { msg, blocked } = linkError(e, false);
        ui = { status: "choose", choices: FALLBACK_CHOICES, pick: 1, err: msg, blocked };
      }
    }
    ui.cached = { choices: ui.choices, pick: ui.pick, suggested: ui.suggested, why: ui.why };
    S.linkUI.set(m.id, ui);
    render();
  }
  async function mintLink(m) {
    const ui = S.linkUI.get(m.id);
    if (!ui || ui.status !== "choose") return;
    const sel = document.querySelector(`[data-lbox="${m.id}"] input[type=radio]:checked`);
    const i = sel ? Number(sel.value) : ui.pick;
    const ch = ui.choices[i];
    if (!ch) return;
    S.linkUI.set(m.id, { ...ui, pick: i, status: "minting", err: "" });
    render();
    try {
      if (!mcp) throw { code: "not_granted" };
      const res = await mcp.callTool(LINKS, "mint_link", { destination: ch.destination }, NO_CACHE);
      const p = payloadOf(res) || {};
      const link = typeof p.short_link === "string" ? p.short_link : "";
      if (!/polymarket\.com\/r\//i.test(link)) throw { code: "desk_error", message: p.error ? "The link service said no: " + p.error : "No link came back." };
      const line = ch.cta.trim() + " " + VD.bare(link);
      touchLocal(m.id, { linkLine: line });
      S.linkUI.set(m.id, { status: "closed", cached: ui.cached });
      render();
      toast("New link added: " + VD.bare(link));
      mark(m.id, { action: "link", line, url: link.startsWith("http") ? link : "https://" + link, destination: ch.destination });
    } catch (e) {
      const { msg, blocked } = linkError(e, true);
      S.linkUI.set(m.id, { ...ui, pick: i, status: "choose", err: msg, blocked });
      render();
    }
  }

  // ── posted / skip / back to post ────────────────────────────────────────
  async function act(m, action) {
    if (!mcp) return toast("This view cannot reach the desk");
    if (S.busy.has(m.id)) return;
    if (DK.copied.id === m.id) DK.copied = { id: 0, at: 0 };   // back from X: the copy is done
    S.busy.set(m.id, { act: action });
    render();
    try {
      const res = await mcp.callTool(DESK, "board_post", { path: `/board/draft/${m.id}`, body: { action } }, NO_CACHE);
      const p = payloadOf(res) || {};
      if (p.error) throw { code: "desk_error", message: String(p.error) };
      if (p.draft) upsert(p.draft);
      S.marksOff = false;          // board_post answered, so a copied mark refused earlier can go again
      toast(action === "posted" ? "Moved to Posted" : action === "skip" ? "Skipped" : "Back in To post");
      refreshFeed(m.lane);
    } catch (e) {
      const code = (e && e.code) || "upstream_error";
      if (code === "desk_error") toast("The desk said: " + e.message);
      else if (code === "server_unavailable" || code === "upstream_error") {
        toast("The desk did not answer. It may have changed anyway, so the board is checking");
        refreshFeed(m.lane);
      } else toast(readError(e, DESK));
    } finally {
      S.busy.delete(m.id);
      render();
    }
  }

  // ── rendering ───────────────────────────────────────────────────────────
  let queued = false;
  function render() {
    if (queued) return;
    queued = true;
    setTimeout(() => { queued = false; draw(); }, 0);
  }
  const setHTML = (el, html) => { if (el && el.__html !== html) { el.innerHTML = html; el.__html = html; } };
  function models() {
    const ctx = { now: Date.now(), newAt: S.newAt, local: S.local };
    return (S.drafts || []).map((d) => VD.model(d, ctx));
  }
  function draw() {
    const now = Date.now();
    const all = models();
    const counts = VD.laneCounts(all, now);
    const h = VD.healthSummary(S.health, now);
    drawNav(counts);
    drawHead(all, counts, now);
    drawHealth(h, now);
    drawNotices(h);
    drawDeck(all, h, counts);
  }
  function drawNav(counts) {
    const n = (lane, v) => (feedOf(lane).drafts ? String(v) : "–");
    setHTML($("#lanenav"), VD.LANES.map((l) => {
      const c = counts[l.key];
      return `<button class="pt-sidenav-item" type="button" data-lane="${l.key}" data-active="${l.key === S.lane}"`
        + `${l.key === S.lane ? ' aria-current="page"' : ""}>${l.label}<span class="end">`
        + `${c.fresh ? `<span class="newdot" title="${c.fresh} new"></span>` : ""}`
        + `<span class="pt-sidenav-badge tnum" title="${c.todo} to post">${n(l.key, c.todo)}</span></span></button>`;
    }).join(""));
    setHTML($("#lanetabs"), VD.LANES.map((l) => {
      const c = counts[l.key];
      return `<button class="lanetab" type="button" data-lane="${l.key}" aria-pressed="${l.key === S.lane}">`
        + `<b class="tnum">${n(l.key, c.todo)}${c.fresh ? `<span class="newdot" title="${c.fresh} new"></span>` : ""}</b>${l.label}</button>`;
    }).join(""));
  }
  const freshLane = (lane) => VD.FRESH_LANES.includes(lane || S.lane);
  // What the deck shows: News To post is the last 24 hours, Older the rest (ROUND2 contract 2).
  function windowText() {
    if (freshLane() && S.show === "todo") return "last 24 hours";
    if (freshLane() && S.show === "older") return "older than 24 hours";
    return "last " + daysText();
  }
  function drawHead(all, counts, now) {
    const info = VD.laneInfo(S.lane);
    const c = counts[S.lane];
    if (S.show === "older" && !freshLane()) S.show = "todo";
    const held = all.filter((m) => m.lane === S.lane && m.status === "held" && !m.older).length;
    $("#route").textContent = info.label;
    $("#title").textContent = info.label;
    $("#eyebrow").textContent = `VALORANT · ${VD.londonDay(now)} · ${windowText()}`;
    $("#foot").textContent = "London " + VD.hm(now);
    const li = (n, label, cls) => `<li${cls ? ` class="${cls}"` : ""}><b class="tnum">${n}</b> ${label}</li>`;
    setHTML($("#tally"), feedOf().drafts ? [
      li(c.todo, "to post"),
      c.fresh ? li(c.fresh, "new", "fresh") : "",
      held ? li(held, "held") : "",
      freshLane() && c.older ? li(c.older, "older") : "",
      li(c.postedToday, "posted today", "wide"),
      li(c.copiedToday, "copied today", "wide"),
    ].join("") : "");
    for (const k of ["todo", "older", "posted", "skipped"]) {
      const el = document.querySelector(`[data-n="${k}"]`);
      if (el) el.textContent = feedOf().drafts ? String(c[k]) : "";
    }
    $('#show [data-v="older"]').hidden = !freshLane();
    setHTML($("#sort"), sortChoices(S.lane).map(([v, label]) =>
      `<button class="pt-seg" type="button" data-v="${v}" aria-pressed="${v === sortOf()}">${label}</button>`).join(""));
    for (const [bar, val] of [["show", S.show], ["size", S.size]]) {
      for (const b of $("#" + bar).querySelectorAll(".pt-seg")) b.setAttribute("aria-pressed", String(b.dataset.v === val));
    }
  }
  function drawHealth(h, now) {
    const btn = $("#health");
    let level = h.level, text = h.text;
    if (S.gate === "connecting") { level = "unknown"; text = "Connecting to VAL Desk"; }
    else if (S.gate === "none") { level = "down"; text = "No connection to VAL Desk"; }
    else if (!S.health && S.healthErr) { level = "unknown"; text = "Desk health unknown"; }
    btn.dataset.level = level;
    btn.querySelector(".pt-live-dot").dataset.level = level;
    btn.querySelector(".htext").textContent = text;
    btn.setAttribute("aria-expanded", String(S.healthOpen));
    const sync = $("#sync");
    const feedAt = feedOf().at;
    if (feedAt) {
      const old = now - feedAt > 3 * 60000;
      setHTML(sync, '<span class="lbl">Updated </span>' + esc(old ? VD.ago(feedAt, now) : VD.hm(feedAt)));
      sync.title = `${VD.laneInfo(S.lane).label} updated ${VD.londonTime(feedAt, now)}`;
      sync.dataset.stale = String(old);
    } else { setHTML(sync, ""); sync.dataset.stale = "false"; }
    const box = $("#healthbox");
    box.hidden = !S.healthOpen;
    if (!S.healthOpen) return;
    if (!S.health) {
      setHTML(box, `<h2>Desk lanes</h2><p class="imgnote">${esc(S.healthErr ? readError({ code: S.healthErr }, DESK) : "Waiting for the desk")}</p>`);
      return;
    }
    const seen = new Map();
    for (const e of h.errors) {
      const t = typeof e === "string" ? e : `${e.source || e.lane || "desk"}: ${e.error || e.message || e.note || ""}`;
      const at = typeof e === "object" ? VD.ts(e.at) : 0;
      const cur = seen.get(t) || { n: 0, at: 0 };
      seen.set(t, { n: cur.n + 1, at: Math.max(cur.at, at) });
    }
    const spend = Number(S.health.spentToday) || 0, cap = Number(S.health.cap) || 0;
    setHTML(box, `<h2>Desk lanes · tick ${esc(h.tickAt ? VD.londonTime(h.tickAt, now) : "never")}`
      + `${cap ? ` · spent $${spend.toFixed(2)} of $${cap.toFixed(0)} today` : ""}</h2>`
      + `<ul class="lanes">${h.items.map((i) => `<li data-state="${i.state}"><span class="st"></span><span><b>${esc(i.name)}</b> `
        + `${esc(i.why || i.note)} <span class="age">${esc(i.at ? VD.londonTime(i.at, now) : "")}</span></span></li>`).join("")}</ul>`
      + (seen.size ? `<h2 style="margin-top:12px">Recent errors</h2><ul class="errs">${[...seen].map(([t, v]) =>
        `<li>${esc(t)}${v.n > 1 ? ` (${v.n}×)` : ""}${v.at ? ` · ${esc(VD.londonTime(v.at, now))}` : ""}</li>`).join("")}</ul>` : ""));
  }
  function laneDown(h) {
    if (!S.health) return [];
    const want = LANE_HEALTH[S.lane] || [];
    return h.items.filter((i) => want.includes(i.lane) && i.state === "down");
  }
  function laneReported(h) {
    const want = LANE_HEALTH[S.lane] || [];
    return !S.health || h.items.some((i) => want.includes(i.lane));
  }
  function drawNotices(h) {
    const out = [];
    const f = feedOf();
    if (S.gate === "ready" && f.err) {
      const allow = f.err.code === "approval_required";
      const tone = DENIALS.has(f.err.code) || f.err.code === "desk_error" ? "red" : "";
      const last = f.drafts && f.at ? ` Showing the update from ${VD.londonTime(f.at)}.` : "";
      out.push(`<div class="notice"${tone ? ` data-tone="${tone}"` : ""}><span>${esc(f.err.msg + last)}</span>`
        + `${allow ? '<button class="pt-btn pt-btn-primary" type="button" data-allow="1">Allow VAL Desk</button>' : ""}</div>`);
    }
    if (f.note) out.push(`<div class="notice" data-tone="blue"><span>${esc(f.note)}</span></div>`);
    if (f.trimmed && f.drafts) {
      // A split feed counts this tab's posts; a desk without the lane filter counts the whole feed.
      const what = f.split ? `The ${VD.laneInfo(S.lane).label} feed` : "The feed";
      out.push(`<div class="notice" data-tone="blue"><span>${what} left out ${f.trimmed} post${f.trimmed === 1 ? "" : "s"} `
        + `to fit the page, the oldest and the finished ones first.</span></div>`);
    }
    const down = laneDown(h);
    if (down.length) {
      out.push(`<div class="notice"><span>${esc(VD.laneInfo(S.lane).label)} may be missing posts: `
        + `${esc(down.map((i) => `${i.name}: ${i.why || i.note}`).join(" · "))}</span></div>`);
    }
    setHTML($("#notices"), out.join(""));
  }

  // A relayed quote's aggregator (contract 6) is named once, as "via RocketBullets", linking to its post.
  const viaOf = (m) => {
    const acct = m.via.replace(/^via\s+/i, "").toLowerCase();
    return m.via ? m.sources.find((s) => s.who.replace(/^@/, "").toLowerCase() === acct) || null : null;
  };
  function viaHtml(m) {
    if (!m.via) return "";
    const s = viaOf(m);
    return s && s.url ? `<a class="via" href="${esc(s.url)}" target="_blank" rel="noopener" title="Relayed by ${esc(s.who)}: open its post">${esc(m.via)}</a>`
      : `<span class="via">${esc(m.via)}</span>`;
  }
  function sourceHtml(m) {
    const skip = viaOf(m);
    return m.sources.filter((s) => s !== skip).slice(0, 3).map((s) => {
      const name = s.lane === "x" && s.who ? "@" + s.who.replace(/^@/, "") : s.who + (SOURCE_KIND[s.lane] ? " · " + SOURCE_KIND[s.lane] : "");
      return s.url
        ? `<a href="${esc(s.url)}" target="_blank" rel="noopener">${esc(name || "Source")}</a>`
        : `<span>${esc(name)}</span>`;
    }).join("");     // spaced, no dots: a dot left at the end of a wrapped line read as a typo
  }
  // The check badge on a photo (ROUND3 contract 1): small, on the picture, never part of what is copied or saved.
  function checkBadge(info) {
    const c = info && VD.checkInfo(info.check);
    return c ? `<span class="ck" data-tone="${c.tone}" title="${esc(c.title)}">${esc(c.label)}</span>` : "";
  }
  function shotsHtml(m) {
    const none = m.hasImages ? "" : (m.imgMsg || (m.hasVideo ? "No poster yet" : "No photos yet"));
    const attr = (slot) => `data-img="${m.id}:${slot}:${esc(m.v)}" data-slot="${slot}"${none ? ` data-none="${esc(none)}"` : ""}`;
    if (m.hasVideo) {
      // A clip's poster keeps the video's own shape (16:9 mostly) instead of a 5:7 slice of it.
      const shape = m.posterShape ? ` style="--shape:${esc(m.posterShape)}"` : "";
      return `<div class="shots" data-clip="1"><button class="shot" type="button" ${attr(1)} data-clip="${m.id}"${shape} `
        + `aria-label="Clip ${m.id}: open the poster and play the clip"><span class="ph"></span>`
        + `<span class="play" aria-hidden="true"></span><span class="tag">Clip${m.clipLength ? " · " + esc(m.clipLength) : ""}</span></button></div>`;
    }
    return `<div class="shots">${[1, 2].map((s) => {
      const info = m.photoInfo[s];
      const what = info && info.caption ? `: ${info.caption}` : "";
      return `<button class="shot" type="button" ${attr(s)} aria-label="Photo ${s} of card ${m.id}${esc(what)}. Check it or choose another">`
        + `<span class="ph"></span>${checkBadge(info)}</button>`;
    }).join("")}</div>`;
  }
  function linkPanel(m) {
    const ui = S.linkUI.get(m.id);
    if (!ui || ui.status === "closed") return "";
    if (ui.status === "loading") return `<div class="linkbox"><span class="lq">Finding the market…</span></div>`;
    if (ui.status === "minting") return `<div class="linkbox"><span class="lq">Making a new link…</span></div>`;
    const head = m.link ? `This card already has ${esc(m.link)}. Make a brand-new link?` : "Make a new Polymarket link for this card?";
    const rows = (ui.choices || []).map((ch, i) => `<label>
        <input type="radio" name="lk-${m.id}" value="${i}" ${i === ui.pick ? "checked" : ""}>
        <span><span class="lcta">${esc(ch.cta)} <span style="color:var(--ink-4)">polymarket.com/r/…</span>${
          i === ui.suggested ? '<span class="ltag">Suggested</span>' : ""}</span>
        <span class="lsub">${esc(ch.label || "")}${Array.isArray(ch.leading) && ch.leading.length ? " · " + esc(ch.leading.join(", ")) : ""}</span>
        ${ch.tie ? `<span class="lsub">Ties to: “${esc(String(ch.tie).replace(/\s+/g, " "))}”</span>` : ""}</span>
      </label>`).join("");
    return `<div class="linkbox" data-lbox="${m.id}">
      <span class="lq">${head}</span>
      ${ui.why ? `<span class="lwhy">${esc(ui.why)}</span>` : ""}
      ${ui.err ? `<span class="lerr">${esc(ui.err)}</span>` : ""}
      <div>${rows}</div>
      <div class="lrow">
        <button class="pt-btn pt-btn-primary" type="button" data-mint="${m.id}" ${ui.blocked ? "disabled" : ""}>Yes, make link</button>
        <button class="pt-btn pt-btn-ghost" type="button" data-unlink="${m.id}">Cancel</button>
      </div>
    </div>`;
  }
  // A clip's counts (ROUND2 contract 3): "1.2M views · 34K likes", "updated 20 min ago" below; nothing when
  // the desk sent no view count. The age fills in place (fillAges), so a minute passing never redraws a card.
  function viewsHtml(m) {
    const parts = VD.viewParts(m);
    if (!m.hasVideo || !parts.length) return "";
    const n = (v) => Number(v).toLocaleString("en-GB");
    const title = `${n(m.views)} views` + (m.likes != null ? ` · ${n(m.likes)} likes` : "")
      + (m.reposts != null ? ` · ${n(m.reposts)} reposts` : "")
      + (m.viewsPerHour ? ` · about ${VD.compact(m.viewsPerHour)} views an hour` : "")
      + (m.viewsAt ? ` · counted ${VD.londonTime(m.viewsAt)}` : "");
    return `<div class="vstats" title="${esc(title)}">${parts.map((x) => `<span><b class="tnum">${esc(x.n)}</b> ${esc(x.label)}</span>`)
      .join('<span class="sep">·</span>')}${m.viewsAt ? `<span class="upd" data-age="${m.viewsAt}" data-pre="updated "></span>` : ""}</div>`;
  }
  function cardHtml(m) {
    const busy = S.busy.get(m.id);
    const dis = busy ? " disabled" : "";
    const pills = [];
    if (m.isNew) pills.push('<span class="pt-pill" data-tone="green" data-fill="true">New</span>');
    if (m.label && m.label !== "QUOTE") pills.push(`<span class="pt-pill" data-tone="${/RUMOR/i.test(m.label) ? "amber" : "blue"}">${esc(m.label)}</span>`);
    if (m.rumor) pills.push('<span class="pt-pill" data-tone="amber">Rumor</span>');
    if (m.kind) pills.push(`<span class="pt-pill">${esc(m.kind)}</span>`);
    if (m.status === "posted") pills.push(`<span class="pt-pill" data-tone="green" data-fill="true">Posted${m.postedAt ? " " + esc(VD.londonTime(m.postedAt)) : ""}</span>`);
    if (m.status === "skipped") pills.push(`<span class="pt-pill">${m.dupe ? "Duplicate" : "Skipped"}</span>`);
    if (m.copiedAt) pills.push(`<span class="pt-pill" data-tone="green">Copied ${esc(VD.londonTime(m.copiedAt))}</span>`);
    if (m.edited) pills.push('<span class="pt-pill" data-tone="blue">Edited</span>');
    const arrived = m.createdAt ? "Reached the desk " + VD.londonTime(m.createdAt) : "";
    const posted = (m.postedKnown ? `Posted ${VD.londonTime(m.freshAt)} London time` : `Happened ${VD.londonTime(m.eventAt)} London time`)
      + (arrived ? ` · ${arrived.toLowerCase()}` : "");
    const primary = busy && busy.label ? esc(busy.label) : m.hasVideo ? "Copy + video" : "Copy + images";
    // News the desk set aside for its age is still his to post: Posted, never "Back to post" (the desk
    // would set it aside again).
    const later = m.ageSkipped
      ? `<button class="pt-btn pt-btn-ghost" type="button" data-act="posted" data-id="${m.id}"${dis}>Posted</button>`
      : m.status === "posted" || m.status === "skipped"
      ? `<button class="pt-btn pt-btn-ghost" type="button" data-act="restore" data-id="${m.id}"${dis}>Back to post</button>`
      : `<button class="pt-btn pt-btn-ghost" type="button" data-act="posted" data-id="${m.id}"${dis}>Posted</button>`
        + `<button class="pt-btn pt-btn-ghost" type="button" data-act="skip" data-id="${m.id}"${dis}>Skip</button>`;
    // The meta line: where it came from on the left, how old it is on the right (the London time on hover).
    // Every card in a tab is that tab's, so the lane is not repeated on each card.
    const when = m.freshAt || m.eventAt;
    return `<article data-id="${m.id}" data-held="${m.status === "held"}" data-new="${m.isNew}">
    <div class="meta">
      <span class="src">${sourceHtml(m) || (m.via ? "" : `<span>${esc(m.laneLabel)}</span>`)}</span>
      ${viaHtml(m)}
      <span class="idx tnum">#${m.id}</span>
      <span class="when tnum" title="${esc(posted)}">${when ? `<span class="age" data-age="${when}"></span><span class="sep">·</span>` : ""}`
        + `<span>${esc(VD.shortTime(m.eventAt) || "Time unknown")}</span></span>
    </div>
    ${viewsHtml(m)}
    <div class="body${m.hasVideo ? " clip" : ""}">
      ${shotsHtml(m)}
      <p class="quote" data-q="${m.id}">${esc(m.text)}</p>
    </div>
    <div class="pills">${pills.join("")}</div>
    ${m.status === "held" ? `<div class="hold" title="${esc(m.heldRaw)}">Held: ${esc(m.held)}</div>` : ""}
    ${m.hasVideo && m.photoNote ? `<p class="imgnote">${esc(m.photoNote)}</p>` : ""}
    ${linkPanel(m)}
    <div class="acts">
      <button class="pt-btn pt-btn-primary" type="button" data-grab="${m.id}"${dis}>${primary}</button>
      <button class="pt-btn pt-btn-outline" type="button" data-edit="${m.id}"${dis}>Edit</button>
      <button class="pt-btn pt-btn-ghost" type="button" data-copy="${m.id}"${dis}>Text only</button><span class="brk" aria-hidden="true"></span>
      <button class="pt-btn pt-btn-outline" type="button" data-link="${m.id}"${dis}>${m.link ? "New link" : "Add link"}</button>
      ${m.edited ? `<button class="pt-btn pt-btn-ghost" type="button" data-unedit="${m.id}"${dis}>Undo edit</button>` : ""}
      <span class="later">${later}</span>
    </div>
  </article>`;
  }

  // ── the deck: a masonry of cards ───────────────────────────────────────
  // Each card goes into the shortest column, newest first (VD.masonry), placed with `translate`, so the
  // DOM keeps the reading order. The deck lays out again when the window is resized, a photo loads, or
  // the tab, filter, sort, search or width changes.
  // Nothing moves under George's hand: what a poll changes (a card in, out, reordered or rewritten)
  // waits while he works on the board (the pointer or the page moving, the pointer resting on a card he
  // reads, a button under the pointer, text selected, an edit, a link box, a save, the two minutes after
  // a copy) or while he is scrolled into the deck. An "N new posts" button says what waits, and brings it in at once. A card that left meanwhile
  // stays in place, faded under a label, until the deck settles. The card he works on still changes in
  // place, and when it grows only the cards below it in its own column make room. Whatever he leaves
  // open (an edit, a selection, the pointer resting on a button) holds the deck for a minute at most, so
  // nothing waits unseen while he is away.
  const GAP = 12;
  const IDLE_MS = 2500;          // the pointer and the page still for this long: George is reading
  const COPY_HOLD_MS = 120000;   // after a copy he is posting on X: the board waits for him this long
  const OPEN_HOLD_MS = 60000;    // the pointer resting on a card, or an edit, link box, selection or focus left open
  const REST_HOLD_MS = 10000;    // the pointer resting on a button, or pressed, holds this long
  const TOP_SLACK = 120;         // scrolled less than this into the deck counts as the top
  const DK = {
    ids: [],                     // the cards laid out, in order (a card that left while held stays, faded)
    recs: new Map(),             // id -> {html, next, el, h, col, placed, enter}
    key: "",                     // tab | show | sort | width | search | page of the last layout
    cols: { n: 1, cw: 0, x0: 0 },
    width: 0,
    held: false,                 // a poll's change waits
    waiting: 0,                  // cards a poll brought, not on the deck yet
    relayout: false,             // a card changed height since the last full layout
    force: false,                // George asked for what waits ("N new posts")
    timer: 0,
    pointerAt: 0, scrollAt: 0, keyAt: 0, downAt: 0, overControl: false, down: false, hoverId: 0,
    acted: new Map(),            // id -> when George last pressed a button on that card
    copied: { id: 0, at: 0 },
  };
  const hasRO = "ResizeObserver" in window;
  const cardRO = hasRO ? new ResizeObserver((entries) => {
    let grew = false;
    for (const en of entries) {
      const rec = DK.recs.get(Number(en.target.dataset.id));
      if (!rec || rec.el !== en.target || !rec.placed) continue;
      const h = en.target.offsetHeight;
      if (h !== rec.h) { rec.h = h; grew = true; }
    }
    if (grew) restackDeck();
  }) : null;
  const gridRO = hasRO ? new ResizeObserver(() => onDeckWidth()) : null;
  function onDeckWidth() {
    const g = $("#grid");
    if (g && g.clientWidth !== DK.width && DK.ids.length) layoutDeck("instant");
  }
  addEventListener("resize", () => requestAnimationFrame(onDeckWidth));

  function htmlEl(html) {
    const t = document.createElement("template");
    t.innerHTML = html.trim();
    return t.content.firstElementChild;
  }
  // Ages ("12 min ago", "updated 20 min ago") are written in place, never part of a card's html.
  function fillAges(root, now) {
    for (const el of root.querySelectorAll("[data-age]")) {
      const t = (el.dataset.pre || "") + VD.age(Number(el.dataset.age), now);
      if (el.textContent !== t) el.textContent = t;
    }
  }
  function makeCard(html) {
    const el = htmlEl(html);
    fillAges(el, Date.now());
    return el;
  }
  function observe(el) {
    if (cardRO) cardRO.observe(el);
    hydrate(el);
  }
  function swapCard(rec, html) {
    rec.next = "";
    const el = makeCard(html);
    if (rec.placed) { el.style.translate = rec.el.style.translate; el.dataset.placed = "1"; }
    const leaving = rec.el.getAttribute("data-leaving");
    if (leaving) el.setAttribute("data-leaving", leaving);
    if (rec.el.isConnected) {
      if (cardRO) cardRO.unobserve(rec.el);
      rec.el.replaceWith(el);
      observe(el);
    }
    rec.el = el;
    rec.html = html;
  }
  function ensureDeck() {
    if ($("#grid")) return;
    $("#deck").innerHTML = '<div class="pmb-col"><div class="grid" id="grid" data-anim="off"></div>'
      + '<div class="empty" id="empty" hidden></div><div class="more" id="more" hidden>'
      + '<button class="pt-btn pt-btn-outline" type="button" data-more="1">Show more</button></div></div>';
    resetDeck();
    const grid = $("#grid");
    if (gridRO) gridRO.observe(grid);
    // A photo that loads may change a card's height: lay out again when George is not at work.
    grid.addEventListener("load", (e) => { if (e.target.tagName === "IMG") { DK.relayout = true; nudge(); } }, true);
  }
  function resetDeck() {
    for (const rec of DK.recs.values()) { if (cardRO) cardRO.unobserve(rec.el); rec.el.remove(); }
    DK.recs.clear();
    DK.ids = []; DK.key = ""; DK.held = false; DK.waiting = 0; DK.relayout = false;
    S.editing.clear();
  }

  // Is George working on the board right now? Then the deck holds still.
  function atWork() {
    const now = Date.now();
    if (S.busy.size) return true;                                        // a save or a copy running
    if (PP.id) return true;                                              // the photo options are open
    if (now - Math.max(DK.pointerAt, DK.scrollAt) < IDLE_MS) return true;
    if (DK.hoverId && now - DK.pointerAt < OPEN_HOLD_MS) return true;       // reading the card under the pointer
    if (DK.copied.id && now - DK.copied.at < COPY_HOLD_MS) return true;
    if ((DK.down && now - DK.downAt < REST_HOLD_MS) || (DK.overControl && now - DK.pointerAt < REST_HOLD_MS)) return true;
    if (now - Math.max(DK.pointerAt, DK.keyAt, DK.downAt, DK.scrollAt) >= OPEN_HOLD_MS) return false;
    if (S.editing.size || !$("#lb").hidden) return true;
    for (const ui of S.linkUI.values()) if (ui && ui.status !== "closed") return true;
    const deck = $("#deck");
    const sel = window.getSelection ? getSelection() : null;
    if (sel && !sel.isCollapsed && sel.anchorNode && deck.contains(sel.anchorNode)) return true;
    const a = document.activeElement;
    if (a && a !== document.body && deck.contains(a)) {
      try { if (a.matches(":focus-visible")) return true; } catch { /* an engine without :focus-visible */ }
    }
    return false;
  }
  // Scrolled no further than the top of the deck: a change there is in plain sight, nothing jumps away.
  function atTop() {
    const g = $("#grid");
    return !g || g.getBoundingClientRect().top > -TOP_SLACK;
  }
  // The card George is on: under the pointer, pressed in the last 30 s, saving, linking or focused.
  function mine(id) {
    if (id === DK.hoverId || id === PP.id || S.busy.has(id) || S.editing.has(id)) return true;
    const ui = S.linkUI.get(id);
    if (ui && ui.status !== "closed") return true;
    if (Date.now() - (DK.acted.get(id) || 0) < 30000) return true;
    const a = document.activeElement;
    return !!(a && a.closest && a.closest(`article[data-id="${id}"]`));
  }
  // Looks again soon. Scrolled into the deck nothing can settle, so the next scroll looks instead.
  function nudge() {
    if (DK.timer) return;
    DK.timer = setTimeout(() => { DK.timer = 0; if (DK.force || atTop()) render(); }, 900);
  }
  function leftLabel(m) {
    if (!m) return "Gone from the desk";
    if (m.status === "posted") return "Moved to Posted";
    if (m.ageSkipped || (m.older && m.status !== "skipped")) return "Moved to Older";
    if (m.status === "skipped") return m.dupe ? "Marked duplicate" : "Skipped";
    if (m.lane !== S.lane) return "Moved to " + VD.laneInfo(m.lane).label;
    return "Left this view";
  }

  // Puts `list` (models, in order) on the deck. key changes when George changes the view, and then the
  // deck lays out at once; a poll's change waits for a calm moment.
  function place(list, key, byId) {
    const user = key !== DK.key;
    const calm = user || DK.force || (!atWork() && atTop());
    let stale = false;
    for (const m of list) {
      const rec = DK.recs.get(m.id);
      if (rec && S.editing.has(m.id)) continue;
      const html = cardHtml(m);
      if (!rec) DK.recs.set(m.id, { html, next: "", el: makeCard(html), h: 0, col: 0, placed: false, enter: false });
      else if (rec.html === html) rec.next = "";
      else if (calm || !rec.placed || mine(m.id)) swapCard(rec, html);
      else { rec.next = html; stale = true; }        // shown when the deck settles, or when he points at it
    }
    const ids = list.map((m) => m.id);
    const same = ids.length === DK.ids.length && ids.every((id, i) => id === DK.ids[i]);
    if (user || DK.force || ((!same || DK.relayout) && calm)) settleDeck(ids, key, user);
    else if (!same) holdDeck(ids, byId);
    else if (DK.held) unholdDeck();
    if (DK.held || DK.relayout || stale) nudge();
    fillAges($("#grid"), Date.now());
    updatePill();
  }
  function settleDeck(ids, key, user) {
    const grid = $("#grid");
    const keep = new Set(ids);
    const before = new Set(DK.ids);
    for (const [id, rec] of DK.recs) {
      if (keep.has(id)) continue;
      if (cardRO) cardRO.unobserve(rec.el);
      rec.el.remove();
      DK.recs.delete(id);
      S.editing.delete(id);
    }
    let prev = null;
    for (const id of ids) {
      const rec = DK.recs.get(id);
      rec.el.removeAttribute("data-leaving");
      const want = prev ? prev.nextElementSibling : grid.firstElementChild;
      if (rec.el !== want) grid.insertBefore(rec.el, want);
      prev = rec.el;
      if (!rec.placed) {
        observe(rec.el);
        rec.enter = !user && before.size > 0 && !before.has(id);     // a poll brought it: it slides in
      }
    }
    DK.ids = ids;
    DK.key = key;
    DK.held = false;
    DK.waiting = 0;
    DK.force = false;
    layoutDeck(user ? "instant" : "glide");
  }
  // The poll undid what waited (a card left and came back): the deck is as laid out.
  function unholdDeck() {
    for (const [id, rec] of DK.recs) {
      if (!rec.placed) DK.recs.delete(id);
      else rec.el.removeAttribute("data-leaving");
    }
    DK.held = false;
    DK.waiting = 0;
  }
  function holdDeck(ids, byId) {
    const want = new Set(ids);
    for (const id of DK.ids) {
      const rec = DK.recs.get(id);
      if (!rec) continue;
      if (want.has(id)) rec.el.removeAttribute("data-leaving");
      else if (!rec.el.hasAttribute("data-leaving")) rec.el.setAttribute("data-leaving", leftLabel(byId.get(id)));
    }
    DK.held = true;
    DK.waiting = ids.filter((id) => { const r = DK.recs.get(id); return !r || !r.placed; }).length;
    nudge();
  }
  function layoutDeck(mode) {
    const grid = $("#grid");
    if (!grid) return;
    DK.width = grid.clientWidth;
    DK.cols = VD.columns(DK.width, S.size, GAP, matchMedia("(max-width: 640px)").matches);
    grid.style.setProperty("--cw", DK.cols.cw + "px");
    const recs = DK.ids.map((id) => DK.recs.get(id)).filter(Boolean);
    for (const r of recs) r.h = r.el.offsetHeight;
    const { pos, height } = VD.masonry(recs.map((r) => r.h), DK.cols.n, DK.cols.cw, GAP, DK.cols.x0);
    paint(recs, pos, height, mode);
    DK.relayout = false;
  }
  function restackDeck() {
    const recs = DK.ids.map((id) => DK.recs.get(id)).filter(Boolean);
    const { pos, height } = VD.restack(recs.map((r) => r.h), recs.map((r) => r.col), DK.cols.n, DK.cols.cw, GAP, DK.cols.x0);
    paint(recs, pos, height, "glide");
    DK.relayout = true;
    nudge();
  }
  function paint(recs, pos, height, mode) {
    const grid = $("#grid");
    grid.dataset.anim = mode === "glide" ? "on" : "off";
    const fresh = [];
    recs.forEach((r, i) => {
      r.col = pos[i].col;
      const t = `${Math.round(pos[i].x)}px ${Math.round(pos[i].y)}px`;
      if (r.el.style.translate !== t) r.el.style.translate = t;
      if (!r.placed) fresh.push(r);
    });
    grid.style.height = Math.ceil(height) + "px";
    if (!fresh.length) return;
    void grid.offsetHeight;       // new cards take their place before a transition can apply to them
    for (const r of fresh) {
      r.placed = true;
      r.el.dataset.placed = "1";
      if (r.enter) {
        const el = r.el;
        el.dataset.enter = "1";
        const done = (e) => { if (e.target === el) { el.removeAttribute("data-enter"); el.removeEventListener("animationend", done); } };
        el.addEventListener("animationend", done);
        setTimeout(() => el.removeAttribute("data-enter"), 900);
      }
      r.enter = false;
    }
  }
  function updatePill() {
    const pill = $("#newpill");
    const show = DK.waiting > 0 && S.gate === "ready";
    pill.hidden = !show;
    if (!show) return;
    const t = `${atTop() ? "" : "↑ "}${DK.waiting} new post${DK.waiting === 1 ? "" : "s"}`;
    if (pill.textContent !== t) pill.textContent = t;
    pill.title = "Show them now";
  }

  function emptyText(h, laneCount, c) {
    const name = VD.laneInfo(S.lane).label;
    if (S.q.trim()) return `Nothing in ${name} matches “${S.q.trim()}”.`;
    if (S.show === "posted") return `Nothing in ${name} marked posted in the last ${daysText()}.`;
    if (S.show === "skipped") return `Nothing in ${name} skipped.`;
    if (S.show === "older") return `Nothing in ${name} older than 24 hours is waiting.`;
    if (!laneReported(h)) return `Nothing in ${name} yet. The ${name.toLowerCase()} lane has not reported to the desk.`;
    if (freshLane() && c && c.older) {
      return `No ${name.toLowerCase()} in the last 24 hours. ${c.older} older post${c.older === 1 ? " waits" : "s wait"} under Older.`;
    }
    if (laneCount) return `${name} is clear. Everything here is posted or skipped.`;
    return `No ${name.toLowerCase()} in the last ${freshLane() ? "24 hours" : daysText()}.`;
  }
  function drawDeck(all, h, counts) {
    const deck = $("#deck");
    const f = feedOf();
    $("#bars").hidden = S.gate !== "ready" || !f.drafts;
    if (S.gate !== "ready" || !f.drafts) {
      if ($("#grid")) resetDeck();
      let html;
      if (S.gate === "none") {
        html = `<div class="gate"><h2>VAL Board</h2><p>${esc(S.gateMsg || "This board reads the VAL Desk connector, which this view cannot reach.")}</p>`
          + `<p>Open the board on claude.ai with the “VAL Desk” connector added in Settings → Connectors, and allow it when the page asks.</p></div>`;
      } else if (S.gate === "connecting") {
        html = '<div class="pmb-col"><div class="empty">Connecting to VAL Desk</div></div>';
      } else {
        html = `<div class="pmb-col"><div class="empty">${esc(f.err ? "No posts to show" : `Loading ${VD.laneInfo(S.lane).label.toLowerCase()}`)}</div></div>`;
      }
      if (deck.__html !== html) { deck.innerHTML = html; deck.__html = html; }
      $("#count").textContent = "";
      updatePill();
      return;
    }
    deck.__html = "";
    ensureDeck();
    const lane = all.filter((m) => m.lane === S.lane);
    const q = S.q.trim().toLowerCase();
    const shown = VD.sortModels(lane.filter((m) => VD.SHOW[S.show](m) && (!q || m.search.includes(q))), sortOf());
    const limit = PAGE * (S.pages[S.lane] || 1);
    const list = shown.slice(0, limit);
    place(list, [S.lane, S.show, sortOf(), S.size, q, limit].join("|"), new Map(all.map((m) => [m.id, m])));
    const empty = $("#empty");
    empty.hidden = DK.ids.length > 0;
    if (!DK.ids.length) empty.textContent = emptyText(h, lane.length, counts[S.lane]);
    $("#more").hidden = shown.length <= limit;
    // The Show bar already counts the cards: the count speaks only for a search or a long list.
    $("#count").textContent = q ? `${shown.length} match${shown.length === 1 ? "" : "es"}`
      : shown.length > list.length ? `${list.length} of ${shown.length}` : "";
  }

  // ── photo options (ROUND3 contracts 1-3) ────────────────────────────────
  // Clicking a card's photo opens this panel: the two photos on the card with their caption, credit and check,
  // a Swap button, and the desk's other photos grouped by subject (each person, each team with its logo card,
  // event frames). One click puts an option in photo 1 or photo 2 (board_post setphoto), on the desk.
  // Option thumbs come from /board/opt64, through the same queue as the card photos (3 at a time, panel first).
  const PP = {
    id: 0, slot: 1,              // the card, and the photo George clicked (its buttons lead)
    from: null,                  // what had focus before, for when it closes
    state: "closed",             // loading | ready | error | none | closed
    data: null,                  // VD.photoOptions(answer)
    err: "", busy: "", seq: 0,
    // This opening's asks for option thumbs the desk had not made yet: key -> asks again so far, key -> the
    // timer of the next, and the keys still not made after the last (their tiles are left out).
    tries: new Map(), timers: new Map(), gaveUp: new Set(),
  };
  const ppEl = () => $("#pp");
  function openPanel(id, slot, from) {
    const m = modelById(id);
    if (!m || m.hasVideo) return;
    Object.assign(PP, { id: m.id, slot: slot === 2 ? 2 : 1, from: from || document.activeElement, state: "loading",
      data: null, err: "", busy: "" });
    resetOptAsks();
    DK.acted.set(m.id, Date.now());
    const pp = ppEl();
    pp.hidden = false;
    document.documentElement.classList.add("pp-open");
    drawPanel();
    const sheet = pp.querySelector(".ppsheet");
    if (sheet) sheet.focus();
    loadPanel();
  }
  function closePanel() {
    const pp = ppEl();
    if (pp.hidden) return;
    pp.hidden = true;
    pp.innerHTML = "";
    document.documentElement.classList.remove("pp-open");
    const id = PP.id, slot = PP.slot, from = PP.from;
    Object.assign(PP, { id: 0, state: "closed", data: null, err: "", busy: "", from: null });
    resetOptAsks();
    PP.seq++;
    // He is back on that card: the deck waits a moment before it settles anything that came in meanwhile.
    DK.pointerAt = Date.now();
    DK.acted.set(id, Date.now());
    // Back to the photo George clicked (the card may have been redrawn with its new photo meanwhile).
    const back = (from && from.isConnected && from)
      || document.querySelector(`#grid article[data-id="${id}"] .shot[data-slot="${slot}"]`);
    if (back) back.focus({ preventScroll: true });
    render();
  }
  async function loadPanel() {
    const seq = ++PP.seq, id = PP.id;
    PP.state = "loading"; PP.err = "";
    drawPanel();
    let state = "ready", data = null, err = "";
    try {
      const p = await deskGet(`/board/photos/${id}`, {}, NO_CACHE);
      if (p && p.error && /^unknown path/i.test(String(p.error))) state = "none";
      else if (p && p.error) { state = "error"; err = "The desk said: " + String(p.error); }
      else if (!(data = VD.photoOptions(p))) { state = "error"; err = "The desk sent photo options the page cannot read."; }
    } catch (e) {
      state = "error";
      err = readError(e, DESK);
    }
    if (seq !== PP.seq || PP.id !== id) return;
    Object.assign(PP, { state, data, err });
    drawPanel();
  }
  // The slot as the panel shows it: the desk's answer when there is one, else the card's own photoInfo.
  function panelSlot(m, slot) {
    return (PP.data && PP.data.slots[slot]) || (m && m.photoInfo[slot]) || null;
  }
  function slotFigure(m, slot) {
    const info = panelSlot(m, slot);
    const c = info && VD.checkInfo(info.check);
    const img = `${m.id}:${slot}:${m.v}`;
    const lead = slot === PP.slot;
    const what = !info ? "The desk sent no details for this photo yet."
      : info.kind === "logo" ? "Team logo card" : "";
    return `<figure class="ppslot"${lead ? ' data-lead="true"' : ""}>
      <button class="ppshot" type="button" data-img="${esc(img)}" data-ppfull="${slot}" data-fk="full${slot}"
        aria-label="Photo ${slot} now on the card, open it full size"><span class="ph"></span>${checkBadge(info)}</button>
      <figcaption>
        <span class="ppn">Photo ${slot}${c ? ` · <b data-tone="${c.tone}">${esc(c.label)}</b>` : ""}</span>
        ${info && info.caption ? `<span class="ppcap">${esc(info.caption)}</span>` : ""}
        ${info && info.subject && !info.caption ? `<span class="ppcap">${esc(VD.subjectName(info.subject))}</span>` : ""}
        ${info && info.credit ? `<span class="ppcred">${esc(info.credit)}</span>` : ""}
        ${info && info.byHand ? '<span class="ppcred">You picked this one.</span>' : ""}
        ${what ? `<span class="ppcred">${esc(what)}</span>` : ""}
      </figcaption>
    </figure>`;
  }
  // Which slot an option is in now (its key matches the slot's), for the "In photo 1" mark.
  function inSlot(m, key) {
    for (const s of [1, 2]) { const i = panelSlot(m, s); if (i && i.key && i.key === key) return s; }
    return 0;
  }
  function tileHtml(m, o) {
    const c = VD.checkInfo(o.check);
    const now = inSlot(m, o.key);
    const label = o.label || o.caption || VD.subjectName(o.subject) || (o.kind === "logo" ? "Logo" : "Photo");
    const cap = o.caption && o.caption !== label ? o.caption : "";
    const tip = [o.caption || label, o.credit, c && c.label].filter(Boolean).join(" · ");
    const busy = PP.busy;
    const btn = (s) => {
      const mine = busy === `set:${s}:${o.key}`;
      const lead = s === PP.slot;
      return `<button class="pt-btn ${lead ? "pt-btn-primary" : "pt-btn-outline"}" type="button" data-set="${s}"
        data-key="${esc(o.key)}" data-fk="set${s}:${esc(o.key)}"${busy || now === s ? " disabled" : ""}
        aria-label="Use ${esc(label)} as photo ${s}">${mine ? "Setting" : now === s ? `In ${s}` : `Photo ${s}`}</button>`;
    };
    return `<li class="pptile"${now ? ` data-now="${now}"` : ""}>
      <div class="ppthumb" data-opt="${esc(o.key)}" data-kind="${esc(o.kind)}" title="${esc(tip)}"><span class="ph"></span>${checkBadge(o)}
        ${now ? `<span class="nowtag">In photo ${now}</span>` : ""}</div>
      <span class="pplabel">${esc(label)}</span>
      ${cap ? `<span class="ppsub">${esc(cap)}</span>` : ""}
      ${o.credit ? `<span class="ppsub">${esc(o.credit)}</span>` : ""}
      <span class="ppuse">${btn(1)}${btn(2)}</span>
    </li>`;
  }
  function groupsHtml(m) {
    const names = (PP.data ? PP.data.subjects : [m.subject, m.second]).filter(Boolean).map(VD.subjectName);
    const who = names.length ? names.join(" or ") : "this card";
    if (PP.state === "loading") {
      return `<p class="ppstate">Finding other photos of ${esc(who)}…</p><ul class="pptiles" aria-hidden="true">`
        + '<li class="pptile"><div class="ppthumb" data-state="loading"></div></li>'.repeat(4) + "</ul>";
    }
    if (PP.state === "none") {
      return `<p class="ppstate" data-tone="blue">Other photos and logos are not on the desk yet. They come with the desk's photos update.</p>`;
    }
    if (PP.state === "error") {
      return `<p class="ppstate" data-tone="red">${esc(PP.err)}</p>`
        + `<p><button class="pt-btn pt-btn-outline" type="button" data-ppretry="1" data-fk="retry">Try again</button></p>`;
    }
    // Never a tile that cannot show: a photo the desk says never will (gone), or one still not made after the
    // last ask of this opening (contract 3, George on #520).
    const shown = (o) => { const e = IMG.get("opt:" + o.key); return !(e && e.state === "gone") && !PP.gaveUp.has(o.key); };
    const groups = PP.data ? PP.data.groups.map((g) => ({ ...g, options: g.options.filter(shown) })).filter((g) => g.options.length) : [];
    if (!groups.length) return `<p class="ppstate">No other photos of ${esc(who)} yet.</p>`;
    const kindName = { person: "Player", team: "Team", event: "" };
    return groups.map((g) => `<section class="ppgroup" aria-label="${esc(g.name)}">
        <h3>${esc(g.name)}${kindName[g.kind] ? ` <span>${kindName[g.kind]}</span>` : ""}<span class="n tnum">${g.options.length}</span></h3>
        <ul class="pptiles">${g.options.map((o) => tileHtml(m, o)).join("")}</ul>
      </section>`).join("");
  }
  // The sheet is made once per opening; a redraw replaces its parts, never the scrolling body, so the list
  // stays where George scrolled it and focus stays on the control he used (found again by its data-fk).
  function drawPanel() {
    const pp = ppEl();
    if (pp.hidden || !PP.id) return;
    const m = modelById(PP.id);
    let sheet = pp.querySelector(".ppsheet");
    if (!sheet || Number(sheet.dataset.id) !== PP.id) {
      pp.innerHTML = `<div class="ppsheet" tabindex="-1" role="document" data-id="${PP.id}" data-fk="sheet">`
        + '<header class="pphead"></header><div class="ppbody"><section class="ppcur" aria-label="On the card now"></section>'
        + '<div class="ppgroups"></div></div></div>';
      sheet = pp.querySelector(".ppsheet");
    }
    const a = document.activeElement;
    const fk = a && pp.contains(a) && a.dataset ? a.dataset.fk || "" : "";
    const names = m ? [m.subject, m.second].filter(Boolean).map(VD.subjectName) : [];
    setHTML(sheet.querySelector(".pphead"), `<div class="min0"><p class="pt-eyebrow">Photos · #${PP.id}${m ? " · " + esc(m.laneLabel) : ""}</p>`
      + `<h2 id="pptitle">${m ? esc(names.join(" · ") || "Photos on this card") : "This post has left the desk"}</h2></div>`
      + '<button class="ppx" type="button" data-ppclose="1" aria-label="Close the photo options" data-fk="close">Close</button>');
    setHTML(sheet.querySelector(".ppcur"), !m ? "" : `<div class="ppslots">${slotFigure(m, 1)}${slotFigure(m, 2)}</div>
      ${PP.state !== "ready" ? "" : `<div class="ppswap"><button class="pt-btn pt-btn-outline" type="button" data-swap="1" data-fk="swap"${PP.busy ? " disabled" : ""}>${PP.busy === "swap" ? "Swapping" : "Swap photos"}</button>
        <span class="pphint">Photo 1 is the one X shows first.</span></div>`}
      ${PP.err && PP.state === "ready" ? `<p class="ppstate" data-tone="red" role="alert">${esc(PP.err)}</p>` : ""}
      ${m.photoNote ? `<p class="ppnote">Desk note: ${esc(m.photoNote)}</p>` : ""}`);
    setHTML(sheet.querySelector(".ppgroups"), m ? groupsHtml(m) : "");
    if (fk && !pp.contains(document.activeElement)) {
      const again = [...pp.querySelectorAll("[data-fk]")].find((el) => el.dataset.fk === fk && !el.disabled);
      (again || sheet).focus({ preventScroll: true });
    }
    // Images: the card's two photos (already loaded, mostly), then each option's thumb, ahead of the deck's.
    for (const box of pp.querySelectorAll(".ppshot[data-img]")) {
      const e = IMG.get(box.dataset.img + ":thumb");
      paintBox(box, e, "No photo in this slot");
      if (!e || e.state === "error") { const [id, slot, v] = box.dataset.img.split(":"); want(box.dataset.img + ":thumb", () => getPhoto(id, slot, v, "thumb"), true); }
    }
    const boxes = [...pp.querySelectorAll(".ppthumb[data-opt]")];
    for (const box of boxes.slice().reverse()) {
      const key = box.dataset.opt;
      const e = IMG.get("opt:" + key);
      paintOpt(box, e);
      if (!e || e.state === "error") want("opt:" + key, () => getOpt(key, false), true);
      // Not made yet, and no ask to come (an earlier opening asked): asked again now, past any cached answer.
      else if (e.state === "missing" && !PP.timers.has(key)) { if (!PP.tries.has(key)) PP.tries.set(key, 0); askOpt(key, true); }
    }
  }
  // One click: an option into photo 1 or 2 (board_post setphoto), or swap the two (swapphotos).
  async function panelAct(body, busy) {
    if (PP.busy || !PP.id) return;
    if (!mcp) return toast("This view cannot reach the desk");
    const id = PP.id;
    PP.busy = busy; PP.err = "";
    DK.acted.set(id, Date.now());
    drawPanel();
    let ok = false;
    try {
      const res = await mcp.callTool(DESK, "board_post", { path: `/board/draft/${id}`, body }, NO_CACHE);
      const p = payloadOf(res) || {};
      if (p.error) throw { code: "desk_error", message: String(p.error) };
      if (p.draft) upsert(p.draft);
      ok = true;
      if (PP.id === id && PP.data) {
        const fresh = p.draft ? VD.photoInfoOf(p.draft) : { 1: null, 2: null };
        if (body.action === "swapphotos") {
          const [a, b] = [PP.data.slots[1], PP.data.slots[2]];
          PP.data.slots = { 1: b, 2: a };
        } else {
          const opt = PP.data.groups.flatMap((g) => g.options).find((o) => o.key === body.key);
          PP.data.slots[body.slot] = { ...(opt || {}), ...(fresh[body.slot] || {}), key: body.key };
        }
      }
      toast(body.action === "swapphotos" ? "Photos swapped" : `Photo ${body.slot} set`);
    } catch (e) {
      const code = (e && e.code) || "upstream_error";
      const msg = code === "desk_error" ? "The desk said: " + e.message
        : code === "server_unavailable" || code === "upstream_error" ? "The desk did not answer. The photo may have changed anyway, so the board is checking."
          : readError(e, DESK);
      if (PP.id === id) PP.err = msg;
      toast(msg);
      refreshFeed(VD.laneOf(modelById(id) || {}));
    } finally {
      if (PP.id === id) PP.busy = "";
      render();
      drawPanel();
    }
    // The desk's own view of the slots (keys, captions), quietly.
    if (ok && PP.id === id) {
      try {
        const p = await deskGet(`/board/photos/${id}`, {}, NO_CACHE);
        const data = VD.photoOptions(p);
        if (data && PP.id === id && !PP.busy) { PP.data = data; drawPanel(); }
      } catch { /* the panel keeps what it showed */ }
    }
  }
  // Keyboard: Tab stays in the panel, Escape closes it (the full-size photo first, when one is open).
  function trapTab(e) {
    const pp = ppEl();
    if (pp.hidden || !$("#lb").hidden) return;
    const items = [...pp.querySelectorAll("button:not([disabled]), [href], [tabindex]:not([tabindex='-1'])")]
      .filter((el) => el.offsetParent !== null);
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && (document.activeElement === first || !pp.contains(document.activeElement))) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && (document.activeElement === last || !pp.contains(document.activeElement))) { e.preventDefault(); first.focus(); }
  }

  // ── lightbox ────────────────────────────────────────────────────────────
  let lbFrom = null, lbKey = "";
  function closeLb() {
    const lb = $("#lb");
    if (lb.hidden) return;
    lb.hidden = true;
    const v = lb.querySelector("video");
    if (v) { try { v.pause(); } catch { /* fine */ } }
    lb.innerHTML = "";
    lbKey = "";
    if (lbFrom && lbFrom.isConnected) lbFrom.focus();
  }
  // The full-size photo (from the panel) or a clip's poster (from the card). The photo's caption, credit and
  // check sit under it, so George can double-check who is in it.
  async function openLb(btn) {
    const [id, slot, v] = btn.dataset.img.split(":");
    const thumb = IMG.get(btn.dataset.img + ":thumb");
    if (!thumb || thumb.state !== "ok") return;
    const lb = $("#lb");
    lbFrom = btn;
    const key = lbKey = btn.dataset.img + (btn.dataset.clip ? ":clip" : "");
    const m = modelById(id);
    const info = btn.dataset.clip || !m ? null : PP.id === m.id ? panelSlot(m, Number(slot)) : m.photoInfo[slot];
    const c = info && VD.checkInfo(info.check);
    const about = info ? [info.caption, info.credit].filter(Boolean).join(" · ") : "";
    lb.innerHTML = `<div class="lbin"><img alt="" id="lbimg"><p id="lbcap"></p>${about ? `<p class="lbabout">${esc(about)}</p>` : ""}`
      + `${btn.dataset.clip ? '<p><button class="pt-btn pt-btn-primary" type="button" data-play="' + esc(id) + '">Play clip</button></p>' : ""}</div>`;
    $("#lbimg").src = thumb.url;
    const head = `Photo ${slot}${c ? " · " + c.label : ""}`;
    $("#lbcap").textContent = btn.dataset.clip ? "Clip poster · tap outside to close" : `${head} · loading full size`;
    lb.hidden = false;
    lb.focus();
    if (btn.dataset.clip) return;
    const full = await getPhoto(id, slot, v, "full");
    if (lbKey !== key || lb.hidden) return;
    if (full.state === "ok") {
      $("#lbimg").src = full.url;
      $("#lbcap").textContent = `${head} · full size · ${Math.round(full.bytes / 1024)} KB · tap outside to close`;
    } else $("#lbcap").textContent = `${head} · full size did not load: ${full.reason || "no answer"}`;
  }
  async function playClip(btn) {
    const id = Number(btn.dataset.play);
    btn.disabled = true;
    btn.textContent = "Getting clip";
    const key = lbKey;
    const v = await getVideo(id, (i, n) => { btn.textContent = `Clip part ${i} of ${n}`; });
    if (lbKey !== key || $("#lb").hidden) return;
    if (!v.blob) { btn.textContent = "No clip"; $("#lbcap").textContent = v.reason; return; }
    const video = document.createElement("video");
    video.controls = true; video.playsInline = true; video.src = URL.createObjectURL(v.blob);
    $("#lbimg").replaceWith(video);
    btn.parentElement.remove();
    $("#lbcap").textContent = `Clip · ${Math.round(v.blob.size / 1024)} KB · tap outside to close`;
  }

  // ── toast ───────────────────────────────────────────────────────────────
  let toastT = 0;
  function toast(msg) {
    const t = $("#toast");
    t.textContent = msg;
    t.hidden = false;
    clearTimeout(toastT);
    toastT = setTimeout(() => { t.hidden = true; }, 2800);
  }

  // ── events ──────────────────────────────────────────────────────────────
  const modelById = (id) => {
    const d = (S.drafts || []).find((x) => Number(x.id) === Number(id));
    return d ? VD.model(d, { now: Date.now(), newAt: S.newAt, local: S.local }) : null;
  };
  function setLane(lane) {
    if (!VD.LANE_KEYS.includes(lane)) return;
    S.lane = lane;
    try { history.replaceState(null, "", "#" + lane); } catch { location.hash = lane; }
    retune();
    render();
    window.scrollTo({ top: 0 });
  }
  addEventListener("hashchange", () => { const l = hashLane(); if (l && l !== S.lane) { S.lane = l; retune(); render(); } });

  function busyLabel(m, label) {
    S.busy.set(m.id, { act: "grab", label });
    render();
  }
  async function grab(m) {
    if (S.busy.has(m.id)) return;
    const copied = await copyText(m);   // first: the clipboard needs this click
    busyLabel(m, "Working");
    let result = "";
    try {
      result = m.hasVideo ? await saveVideo(m, (l) => busyLabel(m, l)) : await savePhotos(m, (l) => busyLabel(m, l));
    } catch (e) {
      result = "saving failed: " + photoError(e);
    } finally {
      S.busy.delete(m.id);
      render();
    }
    toast([copied ? "Text copied" : "Text selected, press copy", result].join(" · "));
    if (copied) mark(m.id, { action: "copied" });
  }
  function startEdit(m, btn) {
    const q = liveQuote(m.id);
    if (!q) return;
    S.editing.add(m.id);
    try { q.contentEditable = "plaintext-only"; } catch { q.contentEditable = "true"; }
    if (q.contentEditable !== "plaintext-only") q.contentEditable = "true";
    btn.textContent = "Save";
    q.focus();
  }
  function saveEdit(m) {
    const q = liveQuote(m.id);
    S.editing.delete(m.id);
    if (!q) return render();
    const text = q.innerText.replace(/\r/g, "").replace(/\s+$/, "");
    q.removeAttribute("contenteditable");
    if (text !== m.text) {
      const lines = text.split("\n").filter((l) => VD.LINK_RE.test(l));
      const patch = { edit: text };
      if (m.link || lines.length) patch.linkLine = lines.length ? lines[lines.length - 1].trim() : "";
      touchLocal(m.id, patch);
      if (m.link && !lines.length) mark(m.id, { action: "link", line: "", url: "" });
      toast("Edit saved in this browser");
    }
    const rec = DK.recs.get(m.id);
    if (rec) rec.html = "";
    render();
  }

  document.addEventListener("click", async (e) => {
    const t = e.target;
    const laneBtn = t.closest("[data-lane]");
    if (laneBtn) return setLane(laneBtn.dataset.lane);
    if (t.closest("#lb")) {
      const play = t.closest("button[data-play]");
      if (play) return playClip(play);
      if (!t.closest("video")) closeLb();
      return;
    }
    if (t.closest("#pp")) {
      DK.acted.set(PP.id, Date.now());
      if (!t.closest(".ppsheet") || t.closest("[data-ppclose]")) return closePanel();
      const full = t.closest("[data-ppfull]");
      if (full) {
        if (full.dataset.state === "ok") return openLb(full);
        if (full.dataset.state === "error") { IMG.delete(full.dataset.img + ":thumb"); return drawPanel(); }
        return;
      }
      const set = t.closest("button[data-set]");
      if (set && !set.disabled) return panelAct({ action: "setphoto", slot: set.dataset.set, key: set.dataset.key }, `set:${set.dataset.set}:${set.dataset.key}`);
      const swap = t.closest("button[data-swap]");
      if (swap && !swap.disabled) return panelAct({ action: "swapphotos" }, "swap");
      if (t.closest("[data-ppretry]")) return loadPanel();
      const thumb = t.closest(".ppthumb[data-opt]");
      if (thumb && thumb.dataset.state === "error") { IMG.delete("opt:" + thumb.dataset.opt); return drawPanel(); }
      return;
    }
    const seg = t.closest(".pt-seg");
    if (seg) {
      const bar = seg.parentElement.id;
      if (bar === "show") S.show = seg.dataset.v;
      else if (bar === "sort") S.sorts[S.lane] = seg.dataset.v;
      else if (bar === "size") S.size = seg.dataset.v;
      if (bar !== "show") saveUI();
      return render();
    }
    if (t.closest("#health")) { S.healthOpen = !S.healthOpen; return render(); }
    if (t.closest("#newpill")) {
      // Brings in what waits, at the top of the deck.
      const g = $("#grid");
      if (g && !atTop()) window.scrollTo({ top: Math.max(0, g.getBoundingClientRect().top + scrollY - 160), behavior: "smooth" });
      DK.force = true;
      return render();
    }
    if (t.closest("[data-more]")) { S.pages[S.lane] = (S.pages[S.lane] || 1) + 1; return render(); }
    const allow = t.closest("[data-allow]");
    if (allow) return allowDesk(allow);

    const shot = t.closest(".shot[data-img]");
    if (shot) {
      if (shot.dataset.state === "error") {
        IMG.delete(shot.dataset.img + ":thumb");
        wantThumb(shot, true);
      }
      // A photo opens its card's photo options; a clip's poster opens to play.
      if (!shot.dataset.clip) return openPanel(Number(shot.dataset.img.split(":")[0]), Number(shot.dataset.slot) || 1, shot);
      if (shot.dataset.state === "ok") return openLb(shot);
      if (shot.dataset.state === "missing") return toast(shot.title || "No poster yet");
      return;
    }
    const radio = t.closest('input[type=radio][name^="lk-"]');
    if (radio) { const ui = S.linkUI.get(Number(radio.name.slice(3))); if (ui) ui.pick = Number(radio.value); return; }

    const b = t.closest("button[data-grab],button[data-copy],button[data-edit],button[data-link],button[data-mint],button[data-unlink],button[data-act],button[data-unedit]");
    if (!b || b.disabled) return;
    const id = Number(b.dataset.grab || b.dataset.copy || b.dataset.edit || b.dataset.link || b.dataset.mint
      || b.dataset.unlink || b.dataset.id || b.dataset.unedit);
    const m = modelById(id);
    if (!m) return toast("That post has left the desk");
    DK.acted.set(m.id, Date.now());
    if (b.dataset.grab) return grab(m);
    if (b.dataset.copy) {
      const ok = await copyText(m);
      render();
      toast(ok ? "Text copied" : "Text selected, press copy");
      if (ok) mark(m.id, { action: "copied" });
      return;
    }
    if (b.dataset.edit) return S.editing.has(m.id) ? saveEdit(m) : startEdit(m, b);
    if (b.dataset.unedit) {
      touchLocal(m.id, { edit: undefined, linkLine: undefined });
      toast("Back to the desk's text");
      return render();
    }
    if (b.dataset.link) return openLink(m);
    if (b.dataset.mint) return mintLink(m);
    if (b.dataset.unlink) {
      const ui = S.linkUI.get(m.id);
      S.linkUI.set(m.id, { status: "closed", cached: ui && ui.cached });
      return render();
    }
    if (b.dataset.act) return act(m, b.dataset.act);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (!$("#lb").hidden) closeLb();
      else if (PP.id) closePanel();
      return;
    }
    if (e.key === "Tab" && PP.id) trapTab(e);
  });
  // His hand in the photo options counts as work on that card (the deck holds still behind it).
  for (const ev of ["pointerdown", "keydown"]) {
    $("#pp").addEventListener(ev, () => { DK.keyAt = Date.now(); if (PP.id) DK.acted.set(PP.id, Date.now()); }, { passive: true });
  }
  // Where George's hand is, for the deck's hold (atWork).
  const deckEl = $("#deck");
  deckEl.addEventListener("pointermove", (e) => {
    DK.pointerAt = Date.now();
    const t = e.target && e.target.closest ? e.target : null;
    DK.overControl = !!(t && t.closest("button, a, input, textarea, label, video, [contenteditable], .linkbox"));
    const art = t && t.closest("article[data-id]");
    const id = art ? Number(art.dataset.id) : 0;
    if (id !== DK.hoverId) {
      DK.hoverId = id;
      // The card he points at shows what the desk sent since, before he reads or copies it.
      const rec = id && DK.recs.get(id);
      if (rec && rec.next && rec.placed && !S.editing.has(id)) swapCard(rec, rec.next);
    }
  }, { passive: true });
  deckEl.addEventListener("pointerdown", () => { DK.down = true; DK.pointerAt = DK.downAt = Date.now(); }, { passive: true });
  deckEl.addEventListener("keydown", () => { DK.keyAt = Date.now(); }, { passive: true });
  addEventListener("pointerup", () => { if (DK.down) { DK.down = false; DK.pointerAt = Date.now(); } }, { passive: true, capture: true });
  addEventListener("pointercancel", () => { DK.down = false; }, { passive: true, capture: true });
  deckEl.addEventListener("pointerleave", (e) => {
    DK.overControl = false;
    DK.hoverId = 0;
    if (e.pointerType === "mouse") DK.pointerAt = 0;     // a finger lifts off a tap: that still counts as work
    if (DK.held || DK.relayout) nudge();
  }, { passive: true });
  // Off to another tab (X, most often): his hand is not on the board. A copy still holds it.
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState !== "hidden") return;
    Object.assign(DK, { pointerAt: 0, scrollAt: 0, hoverId: 0, overControl: false, down: false });
    if (DK.held || DK.relayout) nudge();
  });
  addEventListener("scroll", () => {
    DK.scrollAt = Date.now();
    if (DK.held || DK.relayout || DK.force) nudge();
    updatePill();
  }, { passive: true });
  let qT = 0;
  $("#q").addEventListener("input", (e) => {
    clearTimeout(qT);
    qT = setTimeout(() => { S.q = e.target.value; render(); }, 120);
  });
  setInterval(render, 30000);
  // Dev harness only (build.py sets the flag in dist/dev.html): a window onto the page's state.
  if (window.__VD_DEBUG) window.__vd = { S, IMG, queue, DK, PP, OPT_WAIT, unFeeds, atWork, atTop, openPanel, closePanel, get active() { return active; } };

  boot();
})();
