// VAL Board core: the pure functions behind the page (data mapping, paste text, link line, health,
// counts, times). No DOM here, so node can test it: page/test/core.test.js.
(function (root) {
  "use strict";

  const LANES = [
    { key: "news", label: "News", one: "News" },
    { key: "results", label: "Results", one: "Result" },
    { key: "stats", label: "Stats", one: "Stats" },
    { key: "clips", label: "Clips", one: "Clip" },
    { key: "quotes", label: "Quotes", one: "Quote" },
  ];
  const LANE_KEYS = LANES.map((l) => l.key);
  const ALIAS = { quote: "quotes", result: "results", stat: "stats", clip: "clips" };
  const TZ = "Europe/London";
  const MIN = 60000, HOUR = 60 * MIN, DAY = 24 * HOUR;

  // ── the draft's tab ─────────────────────────────────────────────────────
  // The engine sends `lane` (engine/desk/drafts.py desk_lane); this mirrors it for a feed that predates it.
  function laneOf(d) {
    const raw = String((d && d.lane) || "").trim().toLowerCase();
    if (LANE_KEYS.includes(raw)) return raw;
    if (ALIAS[raw]) return ALIAS[raw];
    const cat = String((d && d.category) || "").trim().toLowerCase();
    if ((d && d.hasVideo) || cat === "clip" || cat === "clips") return "clips";
    if (cat === "result" || cat === "results" || cat === "schedule" || (d && d.format === "result")) return "results";
    if (cat === "stat" || cat === "stats" || cat === "meme") return "stats";
    if (cat === "quote") return "quotes";
    return "news";
  }
  const laneInfo = (key) => LANES.find((l) => l.key === key) || LANES[0];

  function ts(v) {
    const n = Date.parse(v || "");
    return Number.isFinite(n) ? n : 0;
  }
  // When it happened: the source's own time, else when the desk saw it, else when it was drafted.
  const eventAt = (d) => ts(d.sourcePostedAt) || ts(d.detectedAt) || ts(d.createdAt);

  // ready | held | posted | skipped. A post is George's to post until he marks it posted or skips it.
  function statusOf(d) {
    const col = d.column;
    if (col === "posted" || (d.posting && d.posting.status === "posted")) return "posted";
    if (col === "skipped" || col === "duplicate") return "skipped";
    if (col === "held") return "held";
    return "ready";
  }

  const safeUrl = (u) => (typeof u === "string" && /^https:\/\//i.test(u.trim()) ? u.trim() : "");

  function sourcesOf(d) {
    const seen = new Set();
    const out = [];
    for (const s of Array.isArray(d.sources) ? d.sources : []) {
      if (!s || typeof s !== "object") continue;
      const who = String(s.who || "").trim();
      const url = safeUrl(s.url);
      const key = who.toLowerCase() + "|" + url;
      if (!who && !url) continue;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ who, lane: String(s.lane || ""), url });
    }
    return out;
  }

  // ── the link line (George, 13 Nov: "<cta> polymarket.com/r/XXXX" above the [@source] line) ─────
  const LINK_RE = /(?:https?:\/\/)?(?:www\.)?polymarket\.com\/r\/\S+/;
  const linkIn = (t) => (String(t || "").match(LINK_RE) || [""])[0];
  const bare = (u) => String(u || "").replace(/^https?:\/\/(?:www\.)?/i, "");

  function withoutLink(t) {
    return String(t || "")
      .split("\n")
      .filter((line) => !LINK_RE.test(line))
      .join("\n")
      .replace(/\n{3,}/g, "\n\n")
      .trim();
  }

  // The closing source line: "[@VALO2ASIA]", "[zikz Stream, Dec 12]", "[Hotspawn]".
  const SOURCE_LINE = /^\[[^\[\]\n]+\]$/;

  function withLink(t, line) {
    const base = withoutLink(t);
    const add = String(line || "").trim();
    if (!add) return base;
    const lines = base.split("\n");
    let i = lines.length - 1;
    while (i >= 0 && !lines[i].trim()) i--;
    if (i > 0 && SOURCE_LINE.test(lines[i].trim())) {
      const head = lines.slice(0, i).join("\n").replace(/\s+$/, "");
      return head + "\n\n" + add + "\n\n" + lines[i].trim();
    }
    return base ? base + "\n\n" + add : add;
  }

  // What George pastes into X: his edit (or the caption), with the newest minted link line in place.
  function pasteText(d, local) {
    local = local || {};
    const text = typeof local.edit === "string" ? local.edit : String(d.caption || "");
    // George's own choice in this browser wins, "" included (he took the link out in an edit).
    const line = typeof local.linkLine === "string" ? local.linkLine : String(d.linkLine || "");
    if (!line) return text.trim();
    if (linkIn(text) && bare(linkIn(text)) === bare(linkIn(line))) return text.trim();
    return withLink(text, line);
  }

  // ── times, always Europe/London ─────────────────────────────────────────
  const fmtCache = {};
  function fmt(opts) {
    const key = JSON.stringify(opts);
    if (!fmtCache[key]) fmtCache[key] = new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...opts });
    return fmtCache[key];
  }
  const dayKey = (ms) => fmt({ year: "numeric", month: "2-digit", day: "2-digit" }).format(ms);
  const hm = (ms) => fmt({ hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(ms);

  // "14:05", "Yesterday 23:10", "Fri 12 Dec 09:00".
  function londonTime(ms, now) {
    if (!ms) return "";
    now = now || Date.now();
    if (dayKey(ms) === dayKey(now)) return hm(ms);
    if (dayKey(ms) === dayKey(now - DAY)) return "Yesterday " + hm(ms);
    return fmt({ weekday: "short", day: "numeric", month: "short" }).format(ms) + " " + hm(ms);
  }
  const londonDay = (ms) => fmt({ weekday: "short", day: "numeric", month: "short" }).format(ms);

  function ago(ms, now) {
    if (!ms) return "never";
    const d = Math.max(0, (now || Date.now()) - ms);
    if (d < 45000) return "just now";
    if (d < HOUR) return Math.round(d / MIN) + "m ago";
    if (d < DAY) return Math.floor(d / HOUR) + "h ago";
    return Math.floor(d / DAY) + "d ago";
  }

  // ── the card model ──────────────────────────────────────────────────────
  // ctx: {now, seenAt, local: Map id -> {edit, linkLine, copiedAt}}
  function model(d, ctx) {
    ctx = ctx || {};
    const local = (ctx.local && ctx.local.get(d.id)) || {};
    const lane = laneOf(d);
    const status = statusOf(d);
    const created = ts(d.createdAt);
    const copiedAt = Math.max(ts(d.copiedAt), ts(local.copiedAt));
    const subject = String(d.photoSubject || "").trim();
    const second = String(d.secondSubject || "").trim();
    const text = pasteText(d, local);
    const v = `${Math.max(1, Number(d.rev) || 1)}.${String(d.imgV || "1")}`;
    return {
      id: Number(d.id),
      lane,
      laneLabel: laneInfo(lane).one,
      status,
      held: status === "held" ? String(d.holdReason || "").replace(/^held:\s*/i, "") || "Held by the desk" : "",
      dupe: d.column === "duplicate",
      label: String(d.label || "").trim(),
      rumor: !!d.rumor && String(d.label || "").toUpperCase() !== "RUMOR",
      kind: d.kind === "update" ? "Update" : "",
      eventAt: eventAt(d),
      createdAt: created,
      copiedAt,
      postedAt: status === "posted" ? ts(d.posting && d.posting.at) || ts(d.postedAt) : 0,
      isNew: !!ctx.seenAt && created > ctx.seenAt && !copiedAt && (status === "ready" || status === "held"),
      sources: sourcesOf(d),
      subject,
      second: second && second.toLowerCase() !== subject.toLowerCase() ? second : "",
      hasImages: !!d.hasImages,
      hasVideo: !!d.hasVideo || lane === "clips",
      imgMsg: String(d.imgMsg || ""),
      v,
      text,
      caption: String(d.caption || ""),
      edited: typeof local.edit === "string" && local.edit !== String(d.caption || ""),
      link: linkIn(text) ? bare(linkIn(text)) : "",
      search: [text, subject, second, sourcesOf(d).map((s) => s.who).join(" "), d.title || ""].join(" ").toLowerCase(),
    };
  }

  // Newest first by when it happened ("event") or when it reached the desk ("arrived"). Held posts
  // go below the ready ones, as the Quote Desk puts its held cards last.
  function sortModels(list, mode) {
    const key = mode === "arrived" ? "createdAt" : "eventAt";
    const out = list.slice().sort((a, b) => b[key] - a[key] || b.id - a.id);
    return [...out.filter((m) => m.status !== "held"), ...out.filter((m) => m.status === "held")];
  }

  const SHOW = {
    todo: (m) => m.status === "ready" || m.status === "held",
    posted: (m) => m.status === "posted",
    skipped: (m) => m.status === "skipped",
  };

  function laneCounts(models, now) {
    const today = dayKey(now || Date.now());
    const out = {};
    for (const l of LANES) out[l.key] = { todo: 0, fresh: 0, posted: 0, skipped: 0, copiedToday: 0, postedToday: 0 };
    for (const m of models) {
      const c = out[m.lane] || out.news;
      if (SHOW.todo(m)) c.todo++;
      if (m.isNew) c.fresh++;
      if (m.status === "posted") c.posted++;
      if (m.status === "skipped") c.skipped++;
      if (m.copiedAt && dayKey(m.copiedAt) === today) c.copiedToday++;
      if (m.postedAt && dayKey(m.postedAt) === today) c.postedToday++;
    }
    return out;
  }

  // ── desk health: one line, and which lanes are down ────────────────────
  const LANE_NAMES = {
    key_twitterapi_key: "X intake", key_anthropic_api_key: "Claude", key_flickr_key: "Flickr search",
    mac_helper: "Mac photos", x_fast: "X fast sweep", x_full: "X full sweep", rss: "RSS", tick: "Tick",
    triage: "Triage", drafts: "Drafts", queue: "Board jobs", quotes: "Quotes", results: "Results",
    stats: "Stats", clips: "Clips", news: "News", photos: "Photos",
  };
  const laneName = (lane) => LANE_NAMES[lane] ||
    String(lane || "").replace(/^key_/, "").replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
  const DOWN_NOTE = /^(off|down|error|failed|failing|stopped|broken|blocked)\b/i;
  const STALE = { tick: 10 * MIN, mac_helper: 20 * MIN };

  function healthSummary(h, now) {
    now = now || Date.now();
    if (!h || typeof h !== "object") return { level: "unknown", text: "Checking the desk", down: [], items: [], tickAt: 0 };
    const tickAt = h.lastTick && Number(h.lastTick.minute) > 0 ? Number(h.lastTick.minute) * MIN : 0;
    const down = [];
    let level = "ok";
    if (h.paused) { down.push("Desk paused"); level = "down"; }
    if (!tickAt) { down.push("No tick yet"); level = "down"; }
    else if (now - tickAt > STALE.tick) { down.push("No tick for " + ago(tickAt, now).replace(" ago", "")); level = "down"; }
    const items = [];
    for (const r of Array.isArray(h.lanes) ? h.lanes : []) {
      if (!r || typeof r !== "object") continue;
      const lane = String(r.lane || "");
      const note = String(r.note || "");
      const at = ts(r.at);
      let state = DOWN_NOTE.test(note) ? "down" : "ok";
      let why = note;
      if (state === "ok" && STALE[lane] && lane !== "tick" && at && now - at > STALE[lane]) {
        state = "down";
        why = "Quiet since " + londonTime(at, now);
      }
      items.push({ lane, name: laneName(lane), note, at, state, why });
      if (state === "down") {
        down.push(lane === "mac_helper" ? "Mac photos quiet " + ago(at, now).replace(" ago", "") : laneName(lane) + " off");
        if (level === "ok") level = "warn";
      }
    }
    const cap = Number(h.cap) || 0;
    if (cap > 0 && Number(h.spentToday) >= cap) { down.push("Spend cap reached"); if (level === "ok") level = "warn"; }
    const text = level === "ok"
      ? "Live · tick " + ago(tickAt, now) + " · all lanes up"
      : (tickAt && level !== "down" ? "Live · tick " + ago(tickAt, now) + " · " : "") + down.join(" · ");
    return { level, text, down, items, tickAt, errors: Array.isArray(h.errors) ? h.errors.slice(0, 6) : [] };
  }

  // ── files ───────────────────────────────────────────────────────────────
  const slug = (s) => String(s || "").normalize("NFKD").replace(/[̀-ͯ]/g, "")
    .replace(/[^A-Za-z0-9]+/g, "-").replace(/^-+|-+$/g, "").toLowerCase().slice(0, 40);
  function photoName(m, slot) {
    const who = slug(slot === 2 && m.second ? m.second : m.subject) || m.lane;
    return `${who}-${m.id}-photo-${slot}.jpg`;
  }
  function videoName(m, mime) {
    const ext = /webm/i.test(mime || "") ? "webm" : "mp4";
    return `${slug(m.subject) || "clip"}-${m.id}-clip.${ext}`;
  }

  // Parts of one base64 answer, in order: {mime, base64}. Answers are {mime, parts, part, data}.
  function joinParts(answers) {
    const list = answers.filter((a) => a && typeof a.data === "string");
    if (!list.length) throw new Error("no parts");
    list.sort((a, b) => Number(a.part) - Number(b.part));
    const want = Number(list[0].parts) || 1;
    if (list.length !== want) throw new Error(`got ${list.length} of ${want} parts`);
    return { mime: String(list[0].mime || "application/octet-stream"), base64: list.map((a) => a.data).join("") };
  }

  // ── one feed per tab ────────────────────────────────────────────────────
  // The page watches /board/feed?days=N&lane=<tab> for each tab, so a day of quotes cannot push the
  // news out of a shared size budget.
  const feedQuery = (lane, days) => ({ days: String(Math.max(1, Number(days) || 2)), lane });

  // One tab's answer, as that tab's drafts. A desk without the lane filter (beta 1) answers every
  // tab with the whole feed and no `lane`, so the drafts are sorted by tab here as well.
  function laneFeed(p, lane) {
    const all = Array.isArray(p && p.drafts) ? p.drafts.filter((d) => d && typeof d === "object" && d.id != null) : [];
    return {
      drafts: all.filter((d) => laneOf(d) === lane),
      split: !!p && p.lane === lane,                 // `trimmed` then counts this tab's posts only
      trimmed: Math.max(0, Number(p && p.trimmed) || 0),
    };
  }

  // Every tab's drafts in one list, each draft once. A draft that moved tabs between two answers sits
  // in both for a moment: the answer fetched last wins. null until some tab has answered.
  function mergeLanes(feeds) {
    const got = Object.values(feeds || {}).filter((f) => f && Array.isArray(f.drafts));
    if (!got.length) return null;
    const byId = new Map();
    for (const f of got.slice().sort((a, b) => (Number(a.at) || 0) - (Number(b.at) || 0))) {
      for (const d of f.drafts) byId.set(Number(d.id), d);
    }
    return [...byId.values()];
  }

  const api = {
    LANES, LANE_KEYS, TZ, laneOf, laneInfo, ts, eventAt, statusOf, safeUrl, sourcesOf, LINK_RE, linkIn, bare,
    withoutLink, withLink, pasteText, londonTime, londonDay, dayKey, hm, ago, model, sortModels, SHOW,
    laneCounts, laneName, healthSummary, slug, photoName, videoName, joinParts, feedQuery, laneFeed, mergeLanes,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.VD = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
