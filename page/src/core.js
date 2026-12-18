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
  // ROUND2 contract 2: News To post shows the last 24 h; anything older waits under "Older".
  const FRESH_MS = DAY;
  const FRESH_LANES = ["news"];
  // A card that arrived since the last poll carries a NEW chip for 10 minutes.
  const NEW_MS = 10 * MIN;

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
  // How fresh it is (ROUND2 contract 2): the original post's time when the draft has one, else its creation time.
  const freshAt = (d) => ts(d.sourcePostedAt) || ts(d.createdAt);
  // A count from the desk (views, likes): a whole number >= 0, or null when the desk sent none.
  function count(v) {
    if (v == null || v === "" || typeof v === "boolean") return null;
    const n = Number(v);
    return Number.isFinite(n) && n >= 0 ? Math.round(n) : null;
  }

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
  // The card's clock, short enough to share a row with the age: "14:05", "Thu 20:44", "12 Dec".
  function shortTime(ms, now) {
    if (!ms) return "";
    now = now || Date.now();
    if (dayKey(ms) === dayKey(now)) return hm(ms);
    if (now - ms < 6 * DAY) return fmt({ weekday: "short" }).format(ms) + " " + hm(ms);
    return fmt({ day: "numeric", month: "short" }).format(ms);
  }

  function ago(ms, now) {
    if (!ms) return "never";
    const d = Math.max(0, (now || Date.now()) - ms);
    if (d < 45000) return "just now";
    if (d < HOUR) return Math.round(d / MIN) + "m ago";
    if (d < DAY) return Math.floor(d / HOUR) + "h ago";
    return Math.floor(d / DAY) + "d ago";
  }

  // A card's age, as George reads it: "just now", "12 min ago", "3 h ago", "2 d ago".
  function age(ms, now) {
    if (!ms) return "";
    const d = Math.max(0, (now || Date.now()) - ms);
    if (d < MIN) return "just now";
    if (d < HOUR) return Math.floor(d / MIN) + " min ago";
    if (d < 2 * DAY) return Math.floor(d / HOUR) + " h ago";
    return Math.floor(d / DAY) + " d ago";
  }

  // 999, 1.2K, 34K, 1.2M, 12M, 1.2B.
  function compact(v) {
    const n = Math.max(0, Math.round(Number(v) || 0));
    if (n < 1000) return String(n);
    const units = [["B", 1e9], ["M", 1e6], ["K", 1e3]];
    for (let i = 0; i < units.length; i++) {
      const [unit, size] = units[i];
      if (n < size) continue;
      const x = n / size;
      const r = x < 10 ? Math.round(x * 10) / 10 : Math.round(x);
      if (r >= 1000 && i > 0) return "1" + units[i - 1][0];
      return String(r).replace(/\.0$/, "") + unit;
    }
    return String(n);
  }

  // A clip's counts (ROUND2 contract 3): [{n: "1.2M", label: "views"}, {n: "34K", label: "likes"}], or []
  // when the desk sent no view count. Likes show only beside a view count.
  function viewParts(m) {
    if (!m || m.views == null) return [];
    const out = [{ n: compact(m.views), label: m.views === 1 ? "view" : "views" }];
    if (m.likes != null) out.push({ n: compact(m.likes), label: m.likes === 1 ? "like" : "likes" });
    return out;
  }
  const viewText = (m) => viewParts(m).map((p) => p.n + " " + p.label).join(" · ");

  // ── photos: what each slot shows and how it was checked (ROUND3 contract 1) ──────────────
  // A slot's check, as a small badge on the photo, so George can double-check at a glance.
  const CHECKS = {
    face: { label: "Face checked", tone: "green", title: "The face matches this person's reference photo." },
    caption: { label: "Caption only", tone: "amber", title: "Picked by Riot's caption and the desk's rules. Nobody checked the face." },
    logo: { label: "Logo", tone: "plain", title: "The team's logo card." },
    event: { label: "Event", tone: "plain", title: "An event or arena frame, no person in it." },
  };
  const PHOTO_KINDS = ["photo", "logo", "event"];
  const text = (v, max) => String(v == null ? "" : v).replace(/\s+/g, " ").trim().slice(0, max || 300);
  // One slot's or option's info: {kind, caption, credit, check, subject, key, label}, or null.
  function photoInfoOne(x) {
    if (!x || typeof x !== "object" || Array.isArray(x)) return null;
    const kind = PHOTO_KINDS.includes(x.kind) ? x.kind : "photo";
    const check = CHECKS[x.check] ? x.check : kind === "logo" ? "logo" : kind === "event" ? "event" : "";
    return { kind, check, caption: text(x.caption), credit: text(x.credit, 200), subject: text(x.subject, 80),
      key: text(x.key, 400), label: text(x.label, 120), byHand: /^george$/i.test(String(x.photoSetBy || x.setBy || "")) };
  }
  // `photoInfo` on a feed row: {"1": {...}, "2": {...}} -> {1: info|null, 2: info|null}. A slot George set by
  // hand (contract 2: photoSetBy "george", on the slot or as {"1": "george"} on the row) says so.
  function photoInfoOf(d) {
    const p = d && d.photoInfo && typeof d.photoInfo === "object" ? d.photoInfo : {};
    const by = d && d.photoSetBy && typeof d.photoSetBy === "object" ? d.photoSetBy : {};
    const one = (s) => {
      const i = photoInfoOne(p[s] || p[Number(s)]);
      if (i && /^george$/i.test(String(by[s] || ""))) i.byHand = true;
      return i;
    };
    return { 1: one("1"), 2: one("2") };
  }
  const checkInfo = (check) => CHECKS[check] || null;
  // "team:Weibo Gaming" -> "Weibo Gaming"; a person's handle stays as it is.
  const subjectName = (s) => text(s, 80).replace(/^(team|event):\s*/i, "");
  const subjectKind = (s) => (/^team:/i.test(String(s || "")) ? "team" : /^event:/i.test(String(s || "")) ? "event" : "person");

  // The /board/photos/<id> answer (contract 3), checked and grouped as George reads it: each person on the
  // card, then each team (its logo card first), then event frames. At most 8 photos a group besides the logo;
  // a key shows once. {id, slots: {1, 2}, groups: [{key, name, kind, options}], subjects, count} or null.
  const GROUP_MAX = 8;
  function photoOptions(p) {
    if (!p || typeof p !== "object" || Array.isArray(p) || p.error) return null;
    const slotsIn = p.slots && typeof p.slots === "object" ? p.slots : {};
    const slots = { 1: photoInfoOne(slotsIn["1"] || slotsIn[1]), 2: photoInfoOne(slotsIn["2"] || slotsIn[2]) };
    const subjects = (Array.isArray(p.subjects) ? p.subjects : []).map((s) => text(s, 80)).filter(Boolean);
    const groups = new Map();
    const seen = new Set();
    for (const raw of Array.isArray(p.options) ? p.options : []) {
      const o = photoInfoOne(raw);
      if (!o || !o.key || seen.has(o.key)) continue;
      seen.add(o.key);
      const kind = o.kind === "event" ? "event" : o.kind === "logo" || subjectKind(o.subject) === "team" ? "team" : "person";
      const gkey = kind === "event" ? "event:" : kind + ":" + subjectName(o.subject).toLowerCase();
      if (!groups.has(gkey)) {
        // The card's own spelling of the name ("Sharks", not the library's "sharks").
        const own = subjects.find((s) => subjectName(s).toLowerCase() === subjectName(o.subject).toLowerCase());
        groups.set(gkey, { key: gkey, kind, name: kind === "event" ? "Event frames" : subjectName(own || o.subject) || "Other photos",
          subject: o.subject, logo: null, options: [] });
      }
      const g = groups.get(gkey);
      if (o.kind === "logo" && !g.logo) g.logo = o;
      else if (g.options.length < GROUP_MAX) g.options.push(o);
    }
    // The card's own subjects first, in the desk's order, within people and within teams.
    const rank = (g) => {
      const i = subjects.findIndex((s) => subjectName(s).toLowerCase() === g.name.toLowerCase());
      return i < 0 ? subjects.length : i;
    };
    const order = { person: 0, team: 1, event: 2 };
    const list = [...groups.values()].map((g, i) => ({ g, i }))
      .sort((a, b) => order[a.g.kind] - order[b.g.kind] || rank(a.g) - rank(b.g) || a.i - b.i)
      .map(({ g }) => ({ key: g.key, kind: g.kind, name: g.name, subject: g.subject,
        options: g.logo ? [g.logo, ...g.options] : g.options }));
    return { id: Number(p.id) || 0, slots, groups: list, subjects, count: list.reduce((n, g) => n + g.options.length, 0) };
  }
  // An option's image: /board/opt64/<key>, the key as one path segment (the desk unquotes each segment).
  const optPath = (key) => "/board/opt64/" + encodeURIComponent(String(key || ""));

  // ROUND3 contract 2: the page never prints "Photo on its way". A slot without bytes is a quiet placeholder
  // that opens the card's photo options, and the desk's notes that promise a photo later are not shown.
  const WAIT_NOTE = /on its way|looking for (more |a |another )?(photo|poster|image)s?/i;
  function slotNote(reason) {
    const s = text(reason, 300);
    if (!s || WAIT_NOTE.test(s) || /^no (image|photo|poster)|no photos? yet/i.test(s)) return "No photo yet";
    if (/missing from storage/i.test(s)) return "Photo file missing";
    if (/not found/i.test(s)) return "Draft gone";
    return s.length > 60 ? s.slice(0, 57) + "…" : s;
  }
  // The desk's photo note for a card (imgMsg), or "" when it only says a photo is coming.
  const photoNote = (msg) => (WAIT_NOTE.test(String(msg || "")) ? "" : text(msg, 200));

  // The desk's hold reasons, in plain words (the original stays in the tooltip).
  const HOLDS = [
    [/^team "([^"]+)" is not in roster_teams and the post gives no flag/i, (m) => `No flag for ${m[1]}: the team is not in the desk's roster yet.`],
    [/^person "([^"]+)" is not in roster_people and the post gives no flag/i, (m) => `No flag for ${m[1]}: not in the desk's roster yet.`],
    [/^team is not named in the post/i, () => "The post does not name the team."],
    [/^copy still fails after one rewrite:\s*/i, (m, s) => "The copy failed the desk's checks twice: " + s.slice(m[0].length)],
  ];
  function holdText(reason) {
    const s = String(reason || "").replace(/^held:\s*/i, "").trim();
    for (const [re, fn] of HOLDS) { const m = s.match(re); if (m) return fn(m, s); }
    return s;
  }

  // A clip's shape and length from the desk's video meta (w, h, durationMs): "1280 / 720", "0:40".
  function videoShape(v) {
    const w = Number(v && v.w) || 0, h = Number(v && v.h) || 0;
    return w > 0 && h > 0 ? `${w} / ${h}` : "";
  }
  function videoLength(v) {
    const s = Math.round((Number(v && v.durationMs) || 0) / 1000);
    return s > 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : "";
  }

  // ROUND3 contract 6: a quote an aggregator relayed carries "via RocketBullets", outside the copy.
  function viaLabel(d) {
    const acct = text(d && d.viaAccount, 60).replace(/^@/, "");
    if (acct) return "via " + acct;
    return String((d && d.via) || "") === "xquote" ? "via X" : "";
  }

  // ── the card model ──────────────────────────────────────────────────────
  // ctx: {now, newAt: Map id -> when the page saw it arrive, local: Map id -> {edit, linkLine, copiedAt}}
  function model(d, ctx) {
    ctx = ctx || {};
    const now = ctx.now || Date.now();
    const local = (ctx.local && ctx.local.get(d.id)) || {};
    const lane = laneOf(d);
    const status = statusOf(d);
    const created = ts(d.createdAt);
    const fresh = freshAt(d);
    const newAt = (ctx.newAt && Number(ctx.newAt.get(Number(d.id)))) || 0;
    const copiedAt = Math.max(ts(d.copiedAt), ts(local.copiedAt));
    const subject = String(d.photoSubject || "").trim();
    const second = String(d.secondSubject || "").trim();
    const copy = pasteText(d, local);
    const v = `${Math.max(1, Number(d.rev) || 1)}.${String(d.imgV || "1")}`;
    const via = viaLabel(d);
    return {
      id: Number(d.id),
      lane,
      laneLabel: laneInfo(lane).one,
      status,
      held: status === "held" ? holdText(d.holdReason) || "Held by the desk" : "",
      heldRaw: status === "held" ? String(d.holdReason || "").replace(/^held:\s*/i, "") : "",
      dupe: d.column === "duplicate",
      label: String(d.label || "").trim(),
      rumor: !!d.rumor && String(d.label || "").toUpperCase() !== "RUMOR",
      kind: d.kind === "update" ? "Update" : "",
      eventAt: eventAt(d),
      freshAt: fresh,
      postedKnown: !!ts(d.sourcePostedAt),
      // News older than 24 h waits under "Older" (ROUND2 contract 2), and so does news the desk set aside
      // for its age (column "skipped", skipReason "Older than 24 h …"): still his to post, not a skip.
      older: FRESH_LANES.includes(lane) && !!fresh && now - fresh > FRESH_MS,
      ageSkipped: FRESH_LANES.includes(lane) && status === "skipped" && /^older than 24\s*h/i.test(String(d.skipReason || "")),
      createdAt: created,
      copiedAt,
      postedAt: status === "posted" ? ts(d.posting && d.posting.at) || ts(d.postedAt) : 0,
      newAt,
      // Arrived since the last poll, within 10 minutes, still to post, and not copied yet.
      isNew: !!newAt && now - newAt < NEW_MS && !copiedAt && (status === "ready" || status === "held"),
      sources: sourcesOf(d),
      subject,
      second: second && second.toLowerCase() !== subject.toLowerCase() ? second : "",
      hasImages: !!d.hasImages,
      hasVideo: !!d.hasVideo || lane === "clips",
      // ROUND2 contract 3 (clips): counts at top level, null when the desk sent none.
      views: count(d.views),
      likes: count(d.likes),
      reposts: count(d.reposts),
      viewsAt: ts(d.viewsAt),
      viewsPerHour: Number.isFinite(Number(d.viewsPerHour)) && d.viewsPerHour != null ? Number(d.viewsPerHour) : null,
      imgMsg: String(d.imgMsg || ""),
      photoNote: photoNote(d.imgMsg),
      photoInfo: photoInfoOf(d),
      posterShape: videoShape(d.video),
      clipLength: videoLength(d.video),
      via,
      v,
      text: copy,
      caption: String(d.caption || ""),
      edited: typeof local.edit === "string" && local.edit !== String(d.caption || ""),
      link: linkIn(copy) ? bare(linkIn(copy)) : "",
      search: [copy, subject, second, sourcesOf(d).map((s) => s.who).join(" "), d.title || "", via].join(" ").toLowerCase(),
    };
  }

  // Newest first by when it happened ("event") or when it reached the desk ("arrived"), or the most
  // viewed first ("views": clips, ROUND2 contract 3; clips without a count go after, newest first).
  // Held posts go below the ready ones, as the Quote Desk puts its held cards last. In the time sorts a
  // card with the NEW chip sits on top while the chip shows, so a new arrival lands at the top.
  function sortModels(list, mode) {
    const key = mode === "arrived" ? "createdAt" : "eventAt";
    const byViews = (a, b) => (b.views == null ? -1 : b.views) - (a.views == null ? -1 : a.views)
      || b.eventAt - a.eventAt || b.id - a.id;
    const out = list.slice().sort(mode === "views" ? byViews : (a, b) => b[key] - a[key] || b.id - a.id);
    const ready = out.filter((m) => m.status !== "held");
    const held = out.filter((m) => m.status === "held");
    if (mode === "views") return [...ready, ...held];
    return [...ready.filter((m) => m.isNew), ...ready.filter((m) => !m.isNew), ...held];
  }

  const waiting = (m) => m.status === "ready" || m.status === "held";
  const SHOW = {
    todo: (m) => waiting(m) && !m.older,
    older: (m) => (waiting(m) && m.older) || m.ageSkipped,
    posted: (m) => m.status === "posted",
    skipped: (m) => m.status === "skipped" && !m.ageSkipped,
  };

  function laneCounts(models, now) {
    const today = dayKey(now || Date.now());
    const out = {};
    for (const l of LANES) out[l.key] = { todo: 0, older: 0, fresh: 0, posted: 0, skipped: 0, copiedToday: 0, postedToday: 0 };
    for (const m of models) {
      const c = out[m.lane] || out.news;
      if (SHOW.todo(m)) c.todo++;
      if (SHOW.older(m)) c.older++;
      if (m.isNew) c.fresh++;
      if (m.status === "posted") c.posted++;
      if (SHOW.skipped(m)) c.skipped++;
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

  // ── what arrived since the last poll ───────────────────────────────────
  // A tab's drafts the page had not seen in that tab, among the ones George still has to post. `seen` is
  // null before the tab's first poll ever, when nothing counts as new. Ids, not times: a draft keeps the
  // id it got when its drafting began, which can be older than the last poll.
  function arrivals(drafts, seen) {
    if (!seen) return [];
    return drafts.filter((d) => d && !seen.has(Number(d.id)) && ["ready", "held"].includes(statusOf(d)))
      .map((d) => Number(d.id));
  }
  // The ids to remember for a tab after a poll: the ones seen before and now, newest 600 (ids only grow).
  function remember(seen, drafts, cap) {
    const all = new Set(seen || []);
    for (const d of drafts) if (d && d.id != null) all.add(Number(d.id));
    return [...all].sort((a, b) => b - a).slice(0, cap || 600);
  }

  // ── the deck's columns ──────────────────────────────────────────────────
  // Narrow, Medium and Wide set the narrowest a card may be; the deck fits as many columns as it can and
  // stretches them to fill the width (a 2000 px screen gets 5 at Medium). One is a single column of at
  // most 720 px, centred. A phone always gets one column.
  const DENSITY = {
    narrow: { min: 220 },
    medium: { min: 300 },
    wide: { min: 380 },
    one: { min: 0, max: 720 },
  };
  const DENSITY_KEYS = Object.keys(DENSITY);
  function columns(width, density, gap, phone) {
    const w = Math.max(0, Math.floor(Number(width) || 0));
    const g = Math.max(0, Number(gap) || 0);
    const p = DENSITY[density] || DENSITY.medium;
    if (phone) return { n: 1, cw: w, x0: 0 };
    if (!p.min) {
      const cw = Math.min(w, p.max);
      return { n: 1, cw, x0: Math.floor((w - cw) / 2) };
    }
    const n = Math.max(1, Math.floor((w + g) / (p.min + g)));
    return { n, cw: Math.max(0, Math.floor((w - (n - 1) * g) / n)), x0: 0 };
  }

  // Masonry: each card goes into the shortest column, in order (newest first); a tie goes left.
  // heights in px -> {pos: [{col, x, y}], height}
  function masonry(heights, n, cw, gap, x0) {
    const cols = new Array(Math.max(1, n)).fill(0);
    const pos = heights.map((h) => {
      let c = 0;
      for (let i = 1; i < cols.length; i++) if (cols[i] < cols[c] - 0.5) c = i;
      const p = { col: c, x: (x0 || 0) + c * (cw + gap), y: cols[c] };
      cols[c] += h + gap;
      return p;
    });
    return { pos, height: Math.max(0, ...cols.map((v) => v - gap)) };
  }
  // The same columns with new heights: each card stays in its column, the cards below it close up or
  // make room. For a card that grew or shrank while George works, so nothing hops to another column.
  function restack(heights, colsOf, n, cw, gap, x0) {
    const cols = new Array(Math.max(1, n)).fill(0);
    const pos = heights.map((h, i) => {
      const c = Math.min(cols.length - 1, Math.max(0, Number(colsOf[i]) || 0));
      const p = { col: c, x: (x0 || 0) + c * (cw + gap), y: cols[c] };
      cols[c] += h + gap;
      return p;
    });
    return { pos, height: Math.max(0, ...cols.map((v) => v - gap)) };
  }

  const api = {
    LANES, LANE_KEYS, TZ, FRESH_MS, FRESH_LANES, NEW_MS, laneOf, laneInfo, ts, eventAt, freshAt, statusOf, safeUrl,
    sourcesOf, LINK_RE, linkIn, bare, withoutLink, withLink, pasteText, londonTime, londonDay, shortTime, dayKey, hm, ago, age,
    compact, viewParts, viewText, model, sortModels, SHOW, laneCounts, laneName, healthSummary, slug, photoName,
    videoName, joinParts, feedQuery, laneFeed, mergeLanes, arrivals, remember, DENSITY, DENSITY_KEYS, columns,
    masonry, restack, CHECKS, GROUP_MAX, photoInfoOne, photoInfoOf, checkInfo, subjectName, subjectKind, photoOptions,
    optPath, slotNote, photoNote, holdText, videoShape, videoLength, viaLabel,
  };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  else root.VD = api;
})(typeof globalThis !== "undefined" ? globalThis : this);
