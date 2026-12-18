// Dev harness only (page/dist/dev.html): a stand-in for claude.ai's window.claude with the
// "VAL Desk" and "Quote Desk Links" connectors and the downloads capability, answering from the
// fixtures captured from the live desk (page/fixtures): News, Results, Stats and Clips as they were on 18 Dec
// 2026 at 19:27 UTC, with the desk's own photo checks and the photo options of three News cards (fixtures/live,
// page/dev/capture_board.py), Quotes from 13 Dec (the live desk had none in the two days before), and two
// edge-case clips from mocks (mocks also fill a tab the live desk leaves empty). Every time reads as if the
// capture was 30 s ago. Nothing here reaches a network: mint_link answers a made-up polymarket.com/r/MOCK link.
//
// NEW arrivals: on load the newest news post, the two newest clips and quotes count as arrived since
// the last poll (the page's remembered ids are seeded without them). The newest news post still to post
// waits outside the feed (window.__mockWaiting): window.__mockArrive() brings it in on the next poll, so it
// slides in at the top with its NEW chip.
//
// Flags: dev.html?mock=flag,flag, or at run time window.__mockFlags.add("down") and then
// window.__mockRefresh() (the Browser pane opens files as data: URLs, which drop the query).
//   nomcp     use("mcp") resolves null (the no-connector screen)
//   approval  the feed watch gets approval_required until "Allow VAL Desk" is clicked
//   down      the desk reports the X full sweep off and a tick 25 minutes old
//   noimg64   the engine has no /board/img64 (beta 1): photos come from board_image
//   nolinks   "Quote Desk Links" is not connected
//   declined  every save prompt is declined
//   empty     the feed has no drafts
//   slow      every call takes 700 ms more
//   nolanefilter  the desk ignores ?lane= and sends no `lane` (beta 1): every tab gets the whole feed
//   toolarge  two days of quotes are response_too_large (the Quotes tab falls back to 24 hours)
//   nophotos  the desk has no /board/photos, /board/opt64, setphoto or swapphotos (an engine before round 3,
//             such as the val-desk-00016 rollback)
//   optfail   /board/photos fails once (the panel's error state and Try again)
//
// Option thumbs (/board/opt64) as the engine makes them since 18 Dec 2026 (desk/previews.py, #520): an option the
// capture had no thumb for ("Not downloaded yet.") answers {missing, retry} on the desk's first ask and has a
// stand-in thumb (a plain "Preview made (mock)" tile) from the second; window.__mockOptHold (a Set of keys) keeps
// answering missing. window.__mockGone is a photo the face rails refused ({missing, gone}). The platform's tool
// cache is emulated for /board/opt64 (it keeps any answer that is not an error, a "missing" too; refresh skips the
// read and stores the new answer; invalidate drops one), and holds on load a "missing" an older desk gave for
// window.__mockStuck, an option whose thumb is there now: a viewer stuck on "No preview" before the fix. Every
// opt64 ask is logged in window.__optAsks ({key, part, refresh, from: "cache" | "desk"}).
(() => {
  "use strict";
  const FIX = window.__FIX;
  const flags = new Set(((new URLSearchParams(location.search)).get("mock") || "").split(",").filter(Boolean));
  const FEED_AT = Date.parse(FIX.live ? FIX.live.at : FIX.feed.at);
  const SHIFT = Date.now() - FEED_AT - 30000;     // fixtures read as if captured 30 s ago
  const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$/;
  const shift = (v) => {
    if (Array.isArray(v)) return v.map(shift);
    if (v && typeof v === "object") { const o = {}; for (const [k, x] of Object.entries(v)) o[k] = shift(x); return o; }
    if (typeof v === "string" && ISO.test(v)) return new Date(Date.parse(v) + SHIFT).toISOString();
    return v;
  };
  const LANES = ["news", "results", "stats", "clips", "quotes"];
  const laneOf = (d) => {
    const l = String(d.lane || "").toLowerCase();
    if (LANES.includes(l)) return l;
    if (d.category === "quote") return "quotes";
    if (d.hasVideo || d.category === "clip") return "clips";
    if (["result", "schedule"].includes(d.category)) return "results";
    if (["stats", "stat", "meme"].includes(d.category)) return "stats";
    return "news";
  };
  // The live capture wins a draft both captures hold; mocks only fill a tab the live desk left empty,
  // plus the two edge-case clips (904 plays the test video, 905 has no poster and no view count).
  const live = FIX.live ? Object.values(FIX.live.lanes).flatMap((f) => f.drafts) : [];
  const liveIds = new Set(live.map((d) => d.id));
  const liveLanes = new Set(live.map(laneOf));
  const mocks = FIX.mocks.drafts.filter((d) => d.lane === "clips" || !liveLanes.has(laneOf(d)));
  // The desk's photo options for a few of the captured News cards (fixtures/live/photos.json, capture_board.py).
  const PHOTOS = FIX.livePhotos || { ids: [], answers: {}, images: {}, missing: {} };
  const drafts = flags.has("empty") ? [] : shift([...live, ...mocks, ...FIX.feed.drafts.filter((d) => !liveIds.has(d.id))]);
  window.__mockPhotoIds = PHOTOS.ids.filter((id) => drafts.some((d) => d.id === id));
  window.__mockFlags = flags;
  const baseHealth = FIX.liveHealth || FIX.health;
  const health = shift(baseHealth);
  health.lastTick = { ...health.lastTick, minute: baseHealth.lastTick.minute + Math.round(SHIFT / 60000) };
  // A post that has not reached the desk yet: __mockArrive() lets it in. The newest news post still to post
  // (not the one the 18 Dec capture shows NEW on load).
  const newsTodo = drafts.filter((d) => laneOf(d) === "news" && !["posted", "skipped", "duplicate", "held"].includes(d.column)
    && !PHOTOS.answers[d.id])     // a card with captured photo options stays on the deck
    .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)) || b.id - a.id);
  const waiting = new Set(newsTodo.length > 2 ? [newsTodo[0].id] : []);
  window.__mockWaiting = [...waiting];
  function healthNow() {
    if (!flags.has("down")) return health;
    return { ...health, lastTick: { ...health.lastTick, minute: health.lastTick.minute - 25 },
      lanes: health.lanes.map((r) => (r.lane === "x_full"
        ? { ...r, note: "Off: the full X sweep failed 3 times: twitterapi.io answered 429." } : r)) };
  }
  // The Browser pane opens this file as a data: URL, where localStorage throws and the clipboard
  // refuses: stand-ins keep the page's own storage and copy paths running (window.__copied).
  try { window.localStorage.getItem("probe"); } catch {
    const mem = new Map();
    const shim = {
      getItem: (k) => (mem.has(k) ? mem.get(k) : null), setItem: (k, v) => { mem.set(k, String(v)); },
      removeItem: (k) => { mem.delete(k); }, clear: () => mem.clear(), key: (i) => [...mem.keys()][i] ?? null,
      get length() { return mem.size; },
    };
    try { Object.defineProperty(window, "localStorage", { value: shim, configurable: true }); } catch { /* keep throwing */ }
  }
  window.__copied = [];
  try {
    Object.defineProperty(navigator, "clipboard", { configurable: true,
      value: { writeText: async (t) => { window.__copied.push(String(t)); } } });
  } catch { /* the real clipboard */ }
  // The page remembers which ids each tab's polls have shown; seeded without the newest few, so those
  // count as arrived since the last poll and carry the NEW chip on load.
  try {
    const NEWEST = { news: 1, clips: 2, quotes: 2 };
    const seen = {};
    for (const lane of LANES) {
      const mine = drafts.filter((d) => laneOf(d) === lane && !waiting.has(d.id));
      const todo = mine.filter((d) => !["posted", "skipped", "duplicate"].includes(d.column))
        .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)) || b.id - a.id);
      const fresh = new Set(todo.slice(0, NEWEST[lane] || 0).map((d) => d.id));
      seen[lane] = mine.map((d) => d.id).filter((id) => !fresh.has(id));
    }
    localStorage.setItem("vd-seenids-v1", JSON.stringify(seen));
    localStorage.removeItem("vd-new-v1");
  } catch { /* fine */ }

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const lag = () => sleep((flags.has("slow") ? 700 : 0) + 60 + Math.random() * 120);
  const result = (obj) => ({ content: [{ type: "text", text: JSON.stringify(obj) }], payload: obj });
  const fail = (code, message, extra) => Object.assign(new Error(message || code), { code, message: message || code }, extra || {});
  const bare = (t) => String(t || "").split("\n").filter((l) => !/polymarket\.com\/r\//.test(l)).join("\n").replace(/\n{3,}/g, "\n\n").trim();

  // ── the desk ──
  // As the engine sends a draft: `lane` on every one (the capture predates it), none on beta 1.
  const asSent = (d) => {
    if (flags.has("nolanefilter")) { const rest = { ...d }; delete rest.lane; return rest; }
    return { ...d, lane: window.VD.laneOf(d) };
  };
  function feed(q) {
    const lane = flags.has("nolanefilter") ? "" : String(q.lane || "");
    const rows = drafts.filter((d) => !waiting.has(d.id)).map(asSent).filter((d) => !lane || d.lane === lane)
      .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)) || b.id - a.id);
    const counts = {};
    for (const d of rows) counts[d.column] = (counts[d.column] || 0) + 1;
    const out = { drafts: rows, counts, at: new Date().toISOString() };
    if (lane) out.lane = lane;
    // The dev page carries the newest 40 of the capture's 179 quotes: the quotes feed says so.
    if (FIX.feed.trimmed && !flags.has("empty") && (!lane || lane === "quotes")) out.trimmed = FIX.feed.trimmed;
    return out;
  }
  function photoB64(id, slot, size) {
    const key = slotImg.get(`${id}-${slot}`) || FIX.mocks.images[`${id}-${slot}`] || `${id}-${slot}`;
    return FIX.img[`${key}-${size}`] || (size === "full" ? FIX.img[`${key}-thumb`] : "") || "";
  }
  function img64(id, slot, q) {
    const d = drafts.find((x) => x.id === id);
    if (!d) return { missing: true, reason: `Draft ${id} not found.` };
    const data = photoB64(id, slot, q.s === "thumb" ? "thumb" : "full");
    if (!data || !d.hasImages) return { missing: true, reason: d.imgMsg || `No image ${slot} for this draft.` };
    const PART = 300000, parts = Math.max(1, Math.ceil(data.length / PART)), part = Number(q.part || 0);
    if (!(part >= 0 && part < parts)) return { error: `This photo has ${parts} parts, counted from 0.` };
    return { mime: "image/jpeg", bytes: Math.floor(data.length * 3 / 4), parts, part, data: data.slice(part * PART, (part + 1) * PART) };
  }
  function video(id, q) {
    const d = drafts.find((x) => x.id === id);
    if (!d || !d.hasVideo) return { error: `Draft ${id} has no clip.` };
    if (id !== 904) return { missing: true, reason: "No clip yet." };
    const PART = 20000, data = FIX.clip, parts = Math.ceil(data.length / PART), part = Number(q.part || 0);
    if (!(part >= 0 && part < parts)) return { error: `This clip has ${parts} parts, counted from 0.` };
    return { mime: "video/mp4", bytes: Math.floor(data.length * 3 / 4), parts, part, data: data.slice(part * PART, (part + 1) * PART) };
  }
  // ── photo options (ROUND3 contract 3), as the live desk answered them ──
  // /board/photos/<id>: the captured answer, its slots as they stand after a pick or a swap here; a card the
  // capture holds no answer for gets its own two slots and no options; a slot George set says so (photoSetBy).
  // /board/opt64/<key>: the option's captured thumb in the img64 shape, a photo a card shows from that card's
  // slot once its options were read, or the desk's reason when it had no bytes. setphoto and swapphotos change
  // the row as desk/photooptions.py does: the slot takes the option's photo and info, marked George's in the row
  // and in the panel's answer (a photo not downloaded yet leaves the old one showing until the Mac helper brings
  // it), imgV goes up and rev stays.
  const slotImg = new Map();         // "<id>-<slot>" -> the thumb a slot shows after a pick or a swap here
  const panelSlots = new Map();      // id -> {1, 2}: /board/photos slots, keys included
  const NO_SLOT = { kind: "", caption: "", credit: "", check: "", subject: "", key: "" };
  const lean = (s) => (s.length > 120 ? s.slice(0, 119).trimEnd() + "…" : s);     // desk/photoinfo.py LEAN_CAPTION
  let optFailed = false;
  function slotsOf(d) {
    if (!panelSlots.has(d.id)) {
      const a = PHOTOS.answers[d.id], info = d.photoInfo || {};
      const fields = (x) => ({ ...NO_SLOT, kind: x.kind || "", caption: x.caption || "", credit: x.credit || "",
        check: x.check || "", subject: x.subject || "" });
      const base = (s) => (a && a.slots && a.slots[s]) || (info[s] ? fields(info[s]) : NO_SLOT);
      const own = (s) => (info[s] && info[s].photoSetBy === "george" ? { ...base(s), photoSetBy: "george" } : base(s));
      panelSlots.set(d.id, { 1: own("1"), 2: own("2") });
    }
    return panelSlots.get(d.id);
  }
  function photosOf(id) {
    const d = drafts.find((x) => x.id === id);
    if (!d) return { error: `Draft ${id} not found.` };
    const a = PHOTOS.answers[id];
    return { id: String(id), slots: slotsOf(d), options: a ? a.options : [],
      subjects: a ? a.subjects : [d.photoSubject, d.secondSubject].filter(Boolean) };
  }
  // The options the capture had no thumb for; the first card's last one is a photo the rails refused, and the
  // first card's first photo with a thumb is the one a viewer's cache is stuck on.
  const firstOpts = (PHOTOS.answers[PHOTOS.ids[0]] || {}).options || [];
  const NOT_MADE = (k) => /not downloaded/i.test(PHOTOS.missing[k] || "");
  window.__mockGone = (firstOpts.filter((o) => NOT_MADE(o.key)).pop() || {}).key || "";
  window.__mockStuck = (firstOpts.find((o) => o.kind === "photo" && PHOTOS.images[o.key]) || {}).key || "";
  window.__mockOptHold = new Set();
  window.__optAsks = [];
  const asked = new Map();           // key -> the desk's asks for its part 0
  let standIn = "";
  function madeThumb() {             // a plain tile: a shot never passes it off as a real photo
    if (standIn) return standIn;
    const c = document.createElement("canvas");
    c.width = 360; c.height = 504;
    const g = c.getContext("2d");
    g.fillStyle = "#2b2f36"; g.fillRect(0, 0, 360, 504);
    g.fillStyle = "#9aa3b2"; g.font = "600 24px sans-serif"; g.textAlign = "center";
    g.fillText("Preview made", 180, 248); g.fillText("(mock)", 180, 280);
    standIn = c.toDataURL("image/jpeg", 0.8).split(",")[1];
    return standIn;
  }
  function opt64(key, q) {
    const n = Number(q.part || 0) ? asked.get(key) || 1 : (asked.get(key) || 0) + 1;
    asked.set(key, n);
    if (key === window.__mockGone)
      return { missing: true, gone: true, reason: "This photo cannot be shown: more than one face in focus, cannot tell which is the subject (3 faces)." };
    const stem = PHOTOS.images[key];
    let data = stem ? FIX.img[`${stem}-thumb`] : "";
    if (!data && /^(flickr|lp):/.test(key))           // desk/photooptions.py _note_slot_photos
      for (const [id, slots] of panelSlots) for (const s of ["1", "2"]) if (!data && slots[s].key === key) data = photoB64(id, s, "thumb");
    if (!data && NOT_MADE(key) && n > 1 && !window.__mockOptHold.has(key)) data = madeThumb();
    if (!data) return { missing: true, reason: PHOTOS.missing[key] || "No image.", retry: true };
    const PART = 300000, parts = Math.max(1, Math.ceil(data.length / PART)), part = Number(q.part || 0);
    if (!(part >= 0 && part < parts)) return { error: `This photo has ${parts} part${parts === 1 ? "" : "s"}, counted from 0.` };
    return { mime: "image/jpeg", bytes: Math.floor(data.length * 3 / 4), parts, part, data: data.slice(part * PART, (part + 1) * PART) };
  }
  function setPhoto(d, body) {
    const slots = slotsOf(d), info = d.photoInfo || {};
    const mine = (x) => (x ? { ...x, photoSetBy: "george" } : null);
    const picked = (x) => (x && x.kind ? { ...x, photoSetBy: "george" } : x);     // an empty slot stays empty
    if (body.action === "swapphotos") {
      const a = slotImg.get(`${d.id}-1`) || FIX.mocks.images[`${d.id}-1`] || `${d.id}-1`;
      const b = slotImg.get(`${d.id}-2`) || FIX.mocks.images[`${d.id}-2`] || `${d.id}-2`;
      slotImg.set(`${d.id}-1`, b); slotImg.set(`${d.id}-2`, a);
      d.photoInfo = { 1: mine(info["2"]), 2: mine(info["1"]) };
      panelSlots.set(d.id, { 1: picked(slots["2"]), 2: picked(slots["1"]) });
    } else {
      const slot = String(body.slot || "");
      if (!["1", "2"].includes(slot)) return 'Send slot "1" or "2".';
      const o = ((PHOTOS.answers[d.id] || {}).options || []).find((x) => x.key === body.key);
      if (!o) return "That option is gone. Open the photo options again.";
      if (PHOTOS.images[o.key]) {          // a logo card, a banked photo or a downloaded event frame: in at once
        const got = { kind: o.kind, caption: o.kind === "logo" ? "" : o.caption, credit: o.credit, check: o.check, subject: o.subject };
        slotImg.set(`${d.id}-${slot}`, PHOTOS.images[o.key]);
        d.photoInfo = { ...info, [slot]: { ...got, caption: lean(got.caption), photoSetBy: "george" } };
        panelSlots.set(d.id, { ...slots, [slot]: { ...got, key: o.key, photoSetBy: "george" } });
        d.hasImages = true;
      } else {
        d.photoInfo = { ...info, [slot]: mine(info[slot]) };
        panelSlots.set(d.id, { ...slots, [slot]: picked(slots[slot]) });
      }
    }
    d.imgV = String((Number(d.imgV) || 1) + 1);
    d.imgMsg = "";
    return "";
  }
  function boardGet(input) {
    const path = String(input.path || ""), q = input.query || {};
    const segs = path.split("?")[0].split("/").filter(Boolean);
    if (path === "/board/feed") return feed(q);
    if (path === "/board/health") return healthNow();
    if (segs[1] === "photos" && segs.length === 3 && !flags.has("nophotos")) {
      if (flags.has("optfail") && !optFailed) { optFailed = true; throw fail("upstream_error", "The desk did not answer."); }
      return photosOf(Number(segs[2]));
    }
    if (segs[1] === "opt64" && segs.length === 3 && !flags.has("nophotos")) return opt64(decodeURIComponent(segs[2]), q);
    if (segs[1] === "img64" && segs.length === 4 && !flags.has("noimg64")) return img64(Number(segs[2]), Number(segs[3]), q);
    if (segs[1] === "video" && segs.length === 3) return video(Number(segs[2]), q);
    return { error: `Unknown path: ${path}.` };
  }
  function boardImage(input) {
    const segs = String(input.path || "").split("/").filter(Boolean);
    if (segs[1] !== "img" || segs.length !== 4) return result({ missing: true, reason: "Unknown image path." });
    const id = Number(segs[2]), slot = Number(segs[3]);
    const d = drafts.find((x) => x.id === id);
    const data = d && d.hasImages ? photoB64(id, slot, (input.query || {}).s === "thumb" ? "thumb" : "full") : "";
    if (!data) return result({ missing: true, reason: (d && d.imgMsg) || `No image ${slot} for this draft.` });
    return { content: [{ type: "image", data, mimeType: "image/jpeg" }] };
  }
  function boardPost(input) {
    const segs = String(input.path || "").split("/").filter(Boolean);
    const body = input.body || {};
    const d = drafts.find((x) => x.id === Number(segs[2]));
    if (segs[1] !== "draft" || !d) return { error: `Draft ${segs[2]} not found.` };
    const now = new Date().toISOString();
    const a = body.action;
    if (a === "copied") { d.copiedAt = now; d.copies = (d.copies || 0) + 1; }
    else if (a === "link") { d.linkLine = body.line || ""; d.linkAt = body.line ? now : ""; }
    else if (a === "posted") Object.assign(d, { column: "posted", posting: { via: "board", status: "posted", at: now, url: "" } });
    else if (a === "skip") Object.assign(d, { column: "skipped", posting: null });
    else if (a === "restore") Object.assign(d, { column: "unsorted", posting: null });
    else if ((a === "setphoto" || a === "swapphotos") && !flags.has("nophotos")) {
      const err = setPhoto(d, body);
      if (err) return { error: err };
    }
    else return { error: `Unknown action: ${a}.` };
    d.rev = a === "copied" || a === "link" || a === "setphoto" || a === "swapphotos" ? d.rev : (d.rev || 1) + 1;
    return { ok: true, draft: asSent(d) };
  }

  // ── links ──
  const ALPHA = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
  function suggest(text) {
    const t = bare(text);
    const d = drafts.find((x) => bare(x.caption) === t) || drafts.find((x) => t.startsWith(bare(x.caption).slice(0, 60)));
    if (d && FIX.suggest[String(d.id)]) return FIX.suggest[String(d.id)];
    return {
      choices: [
        { kind: "general", cta: "Trade on everything VALORANT:", destination: "https://polymarket.com/esports/valorant", label: "Everything VALORANT (VALORANT page)" },
        { kind: "roster", cta: "Predict roster moves:", destination: "https://polymarket.com/esports/valorant/props", label: "Roster moves (VALORANT props page)" },
      ],
      pick: 0, why: "Mock answer: no open market matched this card.",
    };
  }

  // ── watches ──
  const watches = new Set();
  const key = (server, tool, input) => server + "|" + tool + "|" + JSON.stringify(input);
  function deliver(w) {
    if (flags.has("approval") && w.server === "VAL Desk") {
      w.handler({ type: "error", error: fail("approval_required", "Needs approval.") });
      return;
    }
    const q = w.input.query || {};
    if (flags.has("toolarge") && w.input.path === "/board/feed" && q.lane === "quotes" && q.days === "2") {
      w.handler({ type: "error", error: fail("response_too_large", "The answer is over the size limit.") });
      return;
    }
    const obj = boardGet(w.input);
    w.handler({ type: "data", result: { ...result(obj), cache: { storedAt: Date.now(), revalidating: false } } });
  }
  // ── the platform's tool cache, for /board/opt64 ──
  const TOOL_CACHE = new Map();      // JSON input -> {res, at}
  const optInput = (k) => ({ path: "/board/opt64/" + encodeURIComponent(k), query: { s: "thumb", part: "0" } });
  if (window.__mockStuck)            // an older desk's answer, kept an hour ago for 6 hours
    TOOL_CACHE.set(JSON.stringify(optInput(window.__mockStuck)), { res: result({ missing: true, reason: "Not downloaded yet." }), at: Date.now() - 3600e3 });
  function cachedGet(input, c) {
    const k = JSON.stringify(input), hit = TOOL_CACHE.get(k), now = Date.now();
    const log = (from) => window.__optAsks.push({ key: decodeURIComponent(String(input.path).split("/")[3] || ""),
      part: Number((input.query || {}).part || 0), refresh: !!c.refresh, from });
    if (!c.refresh && hit && now - hit.at < (Number(c.staleTime) || 0)) {
      log("cache");
      return { ...hit.res, cache: { storedAt: hit.at, revalidating: false } };
    }
    log("desk");
    const res = result(boardGet(input));
    TOOL_CACHE.set(k, { res, at: now });
    return res;
  }
  async function callTool(server, tool, input, opts) {
    await lag();
    if (server === "Quote Desk Links") {
      if (flags.has("nolinks")) throw fail("server_not_connected", "Quote Desk Links is not connected.");
      if (tool === "suggest_market") { await sleep(500); return result(suggest(input && input.text)); }
      if (tool === "mint_link") {
        await sleep(400);
        let code = "MOCK";
        for (let i = 0; i < 4; i++) code += ALPHA[Math.floor(Math.random() * ALPHA.length)];
        window.__minted = (window.__minted || []).concat([{ destination: input.destination, code }]);
        return result({ short_link: "https://polymarket.com/r/" + code, destination: input.destination });
      }
      throw fail("not_in_manifest", "Not declared.");
    }
    if (server !== "VAL Desk") throw fail("server_not_connected", `${server} is not connected.`);
    flags.delete("approval");            // the click's own call asks, and George says Allow
    if (tool === "board_get") {
      const c = opts && opts.cache;
      if (c && typeof c === "object" && /^\/board\/opt64\//.test(String((input || {}).path || ""))) return cachedGet(input, c);
      return result(boardGet(input || {}));
    }
    if (tool === "board_image") return boardImage(input || {});
    if (tool === "board_post") {
      const out = boardPost(input || {});
      for (const w of watches) if (w.input.path === "/board/feed") setTimeout(() => deliver(w), 50);
      return result(out);
    }
    throw fail("not_in_manifest", "Not declared.");
  }
  const mcp = Object.freeze({
    callTool,
    watchTool(server, tool, input, handler, opts) {
      const w = { server, tool, input, handler, id: key(server, tool, input) };
      watches.add(w);
      setTimeout(() => { if (watches.has(w)) deliver(w); }, 250 + (flags.has("slow") ? 700 : 0));
      const every = Math.max(30000, (opts && opts.refetchInterval) || 0);
      w.timer = opts && opts.refetchInterval ? setInterval(() => watches.has(w) && deliver(w), every) : 0;
      return () => { watches.delete(w); clearInterval(w.timer); };
    },
    async invalidate(server, tool, input) {
      if ((!server || server === "VAL Desk") && (!tool || tool === "board_get")) {
        if (input) TOOL_CACHE.delete(JSON.stringify(input)); else TOOL_CACHE.clear();
      }
      for (const w of watches) {
        if (server && w.server !== server) continue;
        if (tool && w.tool !== tool) continue;
        if (input && JSON.stringify(w.input) !== JSON.stringify(input)) continue;
        setTimeout(() => deliver(w), 80);
      }
    },
    async listTools() { return { servers: [] }; },
  });

  window.__mockRefresh = () => { for (const w of watches) setTimeout(() => deliver(w), 30); };
  // A post reaches the desk: it was drafted just now from a post made 4 minutes ago.
  window.__mockArrive = (id) => {
    const want = id == null ? [...waiting][0] : Number(id);
    const d = drafts.find((x) => x.id === want);
    if (!d || !waiting.delete(want)) return `nothing waiting${id == null ? "" : " with id " + id}`;
    const now = Date.now();
    Object.assign(d, { createdAt: new Date(now).toISOString(), detectedAt: new Date(now).toISOString(),
      sourcePostedAt: new Date(now - 4 * 60000).toISOString() });
    window.__mockRefresh();
    return `draft ${want} arrives with the next poll`;
  };

  // ── downloads ──
  window.__saved = [];
  let firstSave = true;
  const downloads = Object.freeze({
    async save({ filename, data }) {
      await sleep(250);
      if (flags.has("declined")) throw fail("declined", "The viewer said no.");
      if (firstSave) { firstSave = false; throw fail("rate_limited", "A prompt is still open."); }
      const size = data && (data.size != null ? data.size : data.byteLength || String(data).length);
      window.__saved.push({ filename, size, type: data && data.type });
      return { status: "saved" };
    },
  });

  window.claude = Object.freeze({
    use(name) {
      return sleep(150).then(() => {
        if (name === "mcp") return flags.has("nomcp") ? null : mcp;
        if (name === "downloads") return downloads;
        return null;
      });
    },
  });
})();
