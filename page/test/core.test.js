// node --test page/test   (no packages)
"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const VD = require("../src/core.js");

const FEED = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "fixtures", "feed.json"), "utf8"));
const HEALTH = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "fixtures", "health.json"), "utf8"));
const byId = (id) => FEED.drafts.find((d) => d.id === id);
const NOW = Date.parse("2026-12-13T23:30:00.000Z");

// ── lanes ─────────────────────────────────────────────────────────────────
test("lane: the engine's lane wins, older drafts are read from category", () => {
  assert.equal(VD.laneOf({ lane: "results", category: "quote" }), "results");
  assert.equal(VD.laneOf({ lane: "quote", category: "quote" }), "quotes");
  assert.equal(VD.laneOf({ lane: "x", category: "roster" }), "news");
  assert.equal(VD.laneOf({ lane: "rss", category: "result" }), "results");
  assert.equal(VD.laneOf({ category: "stats" }), "stats");
  assert.equal(VD.laneOf({ category: "meme" }), "stats");
  assert.equal(VD.laneOf({ hasVideo: true }), "clips");
  assert.equal(VD.laneOf({ format: "result" }), "results");
  assert.equal(VD.laneOf({}), "news");
  // the live feed captured on 13 Dec (no lane field yet): 179 quotes, 6 news
  const lanes = FEED.drafts.map(VD.laneOf);
  assert.equal(lanes.filter((l) => l === "quotes").length, 179);
  assert.equal(lanes.filter((l) => l === "news").length, 6);
});

test("status follows the column", () => {
  assert.equal(VD.statusOf(byId(182)), "ready");
  assert.equal(VD.statusOf(byId(180)), "held");
  assert.equal(VD.statusOf(byId(183)), "skipped");      // duplicate
  assert.equal(VD.statusOf(byId(185)), "skipped");
  assert.equal(VD.statusOf({ column: "unsorted", posting: { status: "posted" } }), "posted");
  assert.equal(VD.statusOf({ column: "scheduled" }), "ready");
});

// ── one feed per tab ──────────────────────────────────────────────────────
test("feed query: one tab, two days unless told otherwise", () => {
  assert.deepEqual(VD.feedQuery("news", 2), { days: "2", lane: "news" });
  assert.deepEqual(VD.feedQuery("quotes", 1), { days: "1", lane: "quotes" });
  assert.deepEqual(VD.feedQuery("clips", undefined), { days: "2", lane: "clips" });
});

test("lane feed: a split answer keeps its tab and counts its own left-out posts", () => {
  const quotes = FEED.drafts.filter((d) => d.category === "quote").slice(0, 3).map((d) => ({ ...d, lane: "quotes" }));
  const got = VD.laneFeed({ drafts: quotes, lane: "quotes", trimmed: 12, counts: {} }, "quotes");
  assert.equal(got.drafts.length, 3);
  assert.equal(got.split, true);
  assert.equal(got.trimmed, 12);
  // rows without an id, or not objects, are dropped
  assert.equal(VD.laneFeed({ drafts: [null, { caption: "x" }, ...quotes], lane: "quotes" }, "quotes").drafts.length, 3);
  assert.deepEqual(VD.laneFeed({ error: "nope" }, "news"), { drafts: [], split: false, trimmed: 0 });
});

test("lane feed: a desk without the lane filter sends everything, the tab keeps its own", () => {
  // the 13 Dec capture is a beta 1 answer: every lane, no `lane`
  const news = VD.laneFeed(FEED, "news");
  assert.equal(news.split, false);
  assert.deepEqual(news.drafts.map((d) => d.id).sort(), [180, 181, 182, 183, 184, 185]);
  assert.equal(VD.laneFeed(FEED, "quotes").drafts.length, 179);
  assert.equal(VD.laneFeed(FEED, "results").drafts.length, 0);
  // an answer for another tab is not this tab's
  assert.equal(VD.laneFeed({ drafts: [{ id: 1, lane: "news" }], lane: "news" }, "quotes").drafts.length, 0);
});

test("merge: every tab once, null until a tab answers, the later answer wins a moved draft", () => {
  const empty = Object.fromEntries(VD.LANE_KEYS.map((k) => [k, { drafts: null, at: 0 }]));
  assert.equal(VD.mergeLanes(empty), null);
  assert.deepEqual(VD.mergeLanes({ ...empty, stats: { drafts: [], at: 5 } }), []);
  const feeds = {
    ...empty,
    news: { drafts: [{ id: 7, lane: "news", rev: 1 }, { id: 8, lane: "news" }], at: 100 },
    results: { drafts: [{ id: 7, lane: "results", rev: 2 }, { id: 9, lane: "results" }], at: 200 },
  };
  const all = VD.mergeLanes(feeds);
  assert.deepEqual(all.map((d) => d.id).sort(), [7, 8, 9]);
  assert.equal(all.find((d) => d.id === 7).lane, "results");
  feeds.news.at = 300;                          // news answered after the move: its copy wins
  assert.equal(VD.mergeLanes(feeds).find((d) => d.id === 7).lane, "news");
});

test("split feeds keep every tab's count and new mark", () => {
  const feeds = Object.fromEntries(VD.LANE_KEYS.map((k) => [k, {
    drafts: VD.laneFeed({ drafts: FEED.drafts.map((d) => ({ ...d, lane: VD.laneOf(d) })), lane: k }, k).drafts, at: 1 }]));
  const all = VD.mergeLanes(feeds);
  assert.equal(all.length, FEED.drafts.length);
  const newAt = new Map([[179, NOW - 60000], [182, NOW - 60000]]);
  const one = VD.laneCounts(FEED.drafts.map((d) => VD.model(d, { now: NOW, newAt })), NOW);
  const split = VD.laneCounts(all.map((d) => VD.model(d, { now: NOW, newAt })), NOW);
  assert.deepEqual(split, one);
  assert.ok(split.quotes.fresh > 0 && split.quotes.todo > 0);
});

// ── the link line ─────────────────────────────────────────────────────────
const NEWS = "SOURCES 🚨: Xipto Esports 🇹🇭 have reportedly qualified for VCT Pacific Kickoff 2027.\n\n[@VALO2ASIA]";

test("link line goes above the [@source] line, without https://", () => {
  const line = "63% chance Pacific wins an international in 2027: " + VD.bare("https://polymarket.com/r/Ab12Cd");
  assert.equal(VD.withLink(NEWS, line),
    "SOURCES 🚨: Xipto Esports 🇹🇭 have reportedly qualified for VCT Pacific Kickoff 2027.\n\n" +
    "63% chance Pacific wins an international in 2027: polymarket.com/r/Ab12Cd\n\n[@VALO2ASIA]");
});

test("link line above a quote's [Stream, date] line, after the quote", () => {
  const cap = byId(156).caption;
  assert.ok(cap.endsWith("[zikz Stream, Dec 12]"));
  const out = VD.withLink(cap, "Trade on everything VALORANT: polymarket.com/r/Zz9");
  assert.ok(out.endsWith('Can he"\n\nTrade on everything VALORANT: polymarket.com/r/Zz9\n\n[zikz Stream, Dec 12]'));
});

test("no source line: the link line goes last", () => {
  const cap = byId(179).caption;                         // a YouTube quote has no closing source line
  const out = VD.withLink(cap, "Predict roster moves: polymarket.com/r/Q1");
  assert.ok(out.endsWith('showing."\n\nPredict roster moves: polymarket.com/r/Q1'));
});

test("a new link replaces the old one, never stacks", () => {
  const one = VD.withLink(NEWS, "Predict roster moves: polymarket.com/r/A1");
  const two = VD.withLink(one, "Trade on everything VALORANT: polymarket.com/r/B2");
  assert.equal(two.match(/polymarket\.com\/r\//g).length, 1);
  assert.ok(two.includes("Trade on everything VALORANT: polymarket.com/r/B2\n\n[@VALO2ASIA]"));
  assert.equal(VD.withoutLink(two), NEWS);
  // a line written with the scheme is found and removed too
  assert.equal(VD.withoutLink(NEWS.replace("\n\n[", "\n\nGo: https://www.polymarket.com/r/X\n\n[")), NEWS);
});

test("a single newline before the source line still counts", () => {
  const out = VD.withLink("NEW 🚨: G2 🇺🇸 win\n[@G2esports]", "Trade on G2 vs NRG: polymarket.com/r/M1");
  assert.equal(out, "NEW 🚨: G2 🇺🇸 win\n\nTrade on G2 vs NRG: polymarket.com/r/M1\n\n[@G2esports]");
});

test("paste text: caption, George's edit, the saved link line", () => {
  const d = { id: 1, caption: NEWS, linkLine: "Predict roster moves: polymarket.com/r/S1" };
  assert.equal(VD.pasteText(d), VD.withLink(NEWS, d.linkLine));
  assert.equal(VD.pasteText({ caption: NEWS }), NEWS);
  const edit = NEWS.replace("reportedly ", "");
  assert.equal(VD.pasteText(d, { edit }), VD.withLink(edit, d.linkLine));
  const local = { linkLine: "Trade on everything VALORANT: polymarket.com/r/L2" };
  assert.ok(VD.pasteText(d, local).includes("polymarket.com/r/L2") && !VD.pasteText(d, local).includes("/r/S1"));
  // George took the link out in an edit: the desk's saved line stays out
  assert.equal(VD.pasteText(d, { edit: NEWS, linkLine: "" }), NEWS);
  // an edit that already carries that link keeps George's placement
  const placed = "polymarket.com/r/S1 first\n\n" + NEWS;
  assert.equal(VD.pasteText(d, { edit: placed }), placed);
});

// ── models ────────────────────────────────────────────────────────────────
test("model: lane, event time, sources, NEW for ten minutes after a poll brought it", () => {
  const m = VD.model(byId(182), { now: NOW, local: new Map() });
  assert.equal(m.lane, "news");
  assert.equal(m.laneLabel, "News");
  assert.equal(m.eventAt, Date.parse("2026-12-13T10:16:09.000Z"));
  assert.deepEqual(m.sources, [{ who: "VALO2ASIA", lane: "x", url: "https://x.com/VALO2ASIA/status/2132056978042307052" }]);
  assert.equal(m.isNew, false);                         // no poll brought it: nothing is new
  const newAt = new Map([[182, NOW - 9 * 60000], [181, NOW - 11 * 60000], [185, NOW - 60000]]);
  assert.equal(VD.model(byId(182), { now: NOW, newAt }).isNew, true);
  assert.equal(VD.model(byId(182), { now: NOW, newAt }).newAt, NOW - 9 * 60000);
  assert.equal(VD.model(byId(181), { now: NOW, newAt }).isNew, false);   // the ten minutes are up
  assert.equal(VD.model(byId(185), { now: NOW, newAt }).isNew, false);   // a skipped lead is never new
  const copied = VD.model({ ...byId(182), copiedAt: "2026-12-13T23:25:00.000Z" }, { now: NOW, newAt });
  assert.equal(copied.isNew, false);                    // copied means seen
  assert.equal(m.v, "2.1");
});

test("model: held reason, sources must be https", () => {
  const m = VD.model(byId(180), {});
  assert.equal(m.status, "held");
  assert.match(m.held, /not a source the desk knows/);
  const bad = VD.model({ id: 9, caption: "x", sources: [{ who: "a", url: "javascript:alert(1)" }, { who: "a", url: "javascript:alert(1)" }] }, {});
  assert.deepEqual(bad.sources, [{ who: "a", lane: "", url: "" }]);
});

test("model: copied mark from the desk or from this browser", () => {
  const d = { ...byId(182), copiedAt: "2026-12-13T23:01:00.000Z" };
  assert.equal(VD.model(d, {}).copiedAt, Date.parse("2026-12-13T23:01:00.000Z"));
  const local = new Map([[182, { copiedAt: "2026-12-13T23:05:00.000Z" }]]);
  assert.equal(VD.model(d, { local }).copiedAt, Date.parse("2026-12-13T23:05:00.000Z"));
});

test("sort: newest event first, held last; arrived sorts by drafting time", () => {
  const ms = [182, 181, 180].map((id) => VD.model(byId(id), { now: NOW }));
  assert.deepEqual(VD.sortModels(ms, "event").map((m) => m.id), [181, 182, 180]);
  const a = VD.model({ ...byId(182), createdAt: "2026-12-13T23:10:00.000Z" }, { now: NOW });
  assert.deepEqual(VD.sortModels([ms[1], a], "arrived").map((m) => m.id), [182, 181]);
});

test("sort: a NEW card sits on top of the time sorts; a held one stays last", () => {
  const newAt = new Map([[182, NOW - 60000], [180, NOW - 60000]]);
  const ms = [182, 181, 180].map((id) => VD.model(byId(id), { now: NOW, newAt }));
  assert.deepEqual(VD.sortModels(ms, "event").map((m) => m.id), [182, 181, 180]);
  assert.deepEqual(VD.sortModels(ms, "arrived").map((m) => m.id), [182, 181, 180]);
});

// Clips: ROUND2 contract 3 (views, likes, reposts, viewsAt, viewsPerHour at top level).
const clip = (id, views, at, extra) => ({ id, lane: "clips", caption: "clip " + id, column: "unsorted",
  views, sourcePostedAt: at, createdAt: at, ...extra });
const CLIPS = [
  clip(1, 1200, "2026-12-13T20:00:00Z"),
  clip(2, 205235, "2026-12-13T10:00:00Z"),
  clip(3, undefined, "2026-12-13T23:00:00Z"),
  clip(4, 900000, "2026-12-13T09:00:00Z", { column: "held", holdReason: "held: no source" }),
  clip(5, 1200, "2026-12-13T21:00:00Z"),
  clip(6, "abc", "2026-12-13T22:00:00Z"),
];

test("sort: Most viewed first, clips without a count after them newest first, held last", () => {
  const ms = CLIPS.map((d) => VD.model(d, { now: NOW }));
  assert.deepEqual(VD.sortModels(ms, "views").map((m) => m.id), [2, 5, 1, 3, 6, 4]);
  assert.deepEqual(VD.sortModels(ms, "event").map((m) => m.id), [3, 6, 5, 1, 2, 4]);
  // A NEW clip goes on top of Latest, but Most viewed keeps the order of the counts.
  const newAt = new Map([[1, NOW - 60000]]);
  const fresh = CLIPS.map((d) => VD.model(d, { now: NOW, newAt }));
  assert.deepEqual(VD.sortModels(fresh, "views").map((m) => m.id), [2, 5, 1, 3, 6, 4]);
  assert.deepEqual(VD.sortModels(fresh, "event").map((m) => m.id), [1, 3, 6, 5, 2, 4]);
});

test("clip counts: views and likes, hidden when the desk sent none", () => {
  const m = VD.model(clip(1, 1234567, "2026-12-13T20:00:00Z", { likes: 34000, reposts: 12,
    viewsAt: "2026-12-13T23:10:00Z", viewsPerHour: 5000.5 }), { now: NOW });
  assert.deepEqual(VD.viewParts(m), [{ n: "1.2M", label: "views" }, { n: "34K", label: "likes" }]);
  assert.equal(VD.viewText(m), "1.2M views · 34K likes");
  assert.equal(m.reposts, 12);
  assert.equal(m.viewsAt, Date.parse("2026-12-13T23:10:00Z"));
  assert.equal(m.viewsPerHour, 5000.5);
  assert.equal(VD.viewText(VD.model(clip(2, 1, null, { likes: 1 }), {})), "1 view · 1 like");
  assert.equal(VD.viewText(VD.model(clip(3, 50, null), {})), "50 views");
  assert.equal(VD.viewText(VD.model(clip(3, 0, null, { likes: 0 }), {})), "0 views · 0 likes");
  for (const v of [undefined, null, "", -3, "abc", true]) {
    const none = VD.model(clip(4, v, null, { likes: 10 }), {});
    assert.equal(none.views, null);
    assert.deepEqual(VD.viewParts(none), []);
  }
  assert.equal(VD.model(clip(5, 10, null), {}).viewsAt, 0);
});

test("counts per lane", () => {
  const newAt = new Map([[179, NOW - 60000]]);
  const ms = FEED.drafts.map((d) => VD.model(d, { now: NOW, newAt }));
  const c = VD.laneCounts(ms, NOW);
  assert.equal(c.news.todo, 3);                         // 181, 182 ready; 180 held
  assert.equal(c.news.older, 0);
  assert.equal(c.news.skipped, 3);                      // 183 duplicate, 184 and 185 skipped
  assert.equal(c.quotes.todo, 179);
  assert.equal(c.results.todo, 0);
  assert.equal(c.quotes.fresh, 1);
});

test("fresh first: News whose original post is over 24 h old waits under Older", () => {
  const later = Date.parse("2026-12-14T13:30:00.000Z");
  const m = VD.model(byId(182), { now: later });        // posted 13 Dec 10:16 UTC, 27 h before
  assert.equal(m.freshAt, Date.parse("2026-12-13T10:16:09.000Z"));
  assert.equal(m.postedKnown, true);
  assert.equal(m.older, true);
  assert.equal(VD.SHOW.todo(m), false);
  assert.equal(VD.SHOW.older(m), true);
  assert.equal(VD.model(byId(181), { now: later }).older, false);   // 15:24 UTC, 22 h before
  // No original post time: the drafting time counts.
  const noSrc = { ...byId(182), sourcePostedAt: null, createdAt: "2026-12-13T12:00:00.000Z" };
  assert.equal(VD.model(noSrc, { now: later }).freshAt, Date.parse("2026-12-13T12:00:00.000Z"));
  assert.equal(VD.model(noSrc, { now: later }).postedKnown, false);
  assert.equal(VD.model(noSrc, { now: later }).older, true);
  // News only: an old quote or clip stays under To post.
  const q = VD.model({ ...byId(179), createdAt: "2026-12-12T00:00:00.000Z" }, { now: later });
  assert.equal(q.older, false);
  assert.equal(VD.SHOW.todo(q), true);
  assert.equal(VD.model(clip(9, 5, "2026-12-11T00:00:00Z"), { now: later }).older, false);
  // Skipped or posted is never under Older.
  assert.equal(VD.SHOW.older(VD.model(byId(183), { now: later })), false);
  const c = VD.laneCounts(FEED.drafts.map((d) => VD.model(d, { now: later })), later);
  assert.equal(c.news.todo, 2);                         // 181 ready, 180 held
  assert.equal(c.news.older, 1);                        // 182
});

test("fresh first: news the desk set aside for its age sits under Older, not Skipped", () => {
  const later = Date.parse("2026-12-14T13:30:00.000Z");
  const aged = { ...byId(182), column: "skipped", skipReason: "Older than 24 h: posted 13 Dec 10:16" };
  const m = VD.model(aged, { now: later });
  assert.equal(m.ageSkipped, true);
  assert.equal(VD.SHOW.older(m), true);
  assert.equal(VD.SHOW.skipped(m), false);
  assert.equal(VD.SHOW.todo(m), false);
  assert.equal(m.isNew, false);
  // George's own skip, a duplicate, or a quote with the same reason stay where they were.
  assert.equal(VD.model({ ...aged, skipReason: "" }, { now: later }).ageSkipped, false);
  assert.equal(VD.model({ ...aged, column: "duplicate", skipReason: "" }, { now: later }).ageSkipped, false);
  assert.equal(VD.model({ ...byId(179), column: "skipped", skipReason: "Older than 24 h" }, { now: later }).ageSkipped, false);
  const drafts = FEED.drafts.map((d) => (d.id === 182 ? aged : d));
  const c = VD.laneCounts(drafts.map((d) => VD.model(d, { now: later })), later);
  assert.equal(c.news.older, 1);                        // 182, set aside by the desk
  assert.equal(c.news.skipped, 3);                      // 183 duplicate, 184 and 185 skipped
  assert.equal(c.news.todo, 2);
});

test("arrivals: what a tab's poll shows for the first time, still to post", () => {
  const drafts = [182, 181, 180, 183, 185].map(byId);
  assert.deepEqual(VD.arrivals(drafts, null), []);       // the tab's first poll: nothing is new
  const seen = new Set(VD.remember(null, [byId(182)]));
  assert.deepEqual(VD.arrivals(drafts, seen), [181, 180]);   // 183 duplicate and 185 skipped never count
  assert.deepEqual(VD.arrivals(drafts, new Set(VD.remember([...seen], drafts))), []);
  assert.deepEqual(VD.remember([5, 3], [{ id: 4 }, { id: "9" }], 3), [9, 5, 4]);   // the newest ids stay
});

test("numbers and ages read short", () => {
  assert.deepEqual([0, 999, 1000, 1234, 9999, 34000, 999999, 1000000, 1100000, 12345678, 1234567890].map(VD.compact),
    ["0", "999", "1K", "1.2K", "10K", "34K", "1M", "1M", "1.1M", "12M", "1.2B"]);
  assert.equal(VD.age(NOW - 20000, NOW), "just now");
  assert.equal(VD.age(NOW - 12 * 60000, NOW), "12 min ago");
  assert.equal(VD.age(NOW - 59 * 60000 - 59000, NOW), "59 min ago");
  assert.equal(VD.age(NOW - 3 * 3600000, NOW), "3 h ago");
  assert.equal(VD.age(NOW - 47 * 3600000, NOW), "47 h ago");
  assert.equal(VD.age(NOW - 50 * 3600000, NOW), "2 d ago");
  assert.equal(VD.age(NOW + 60000, NOW), "just now");    // a clock a little ahead
  assert.equal(VD.age(0, NOW), "");
});

// ── the deck: columns and masonry ─────────────────────────────────────────
// The deck's width on a screen: minus the sidebar (232), the page's padding (2 x 40) and the well (22).
const deckAt = (screen) => screen - 232 - 80 - 22;

test("columns: 5 at Medium on a 2000 px screen; Narrow, Wide and One each mean something", () => {
  const at = (w, d) => VD.columns(w, d, 12, false);
  assert.deepEqual(VD.DENSITY_KEYS, ["narrow", "medium", "wide", "one"]);
  assert.deepEqual(at(deckAt(2000), "medium"), { n: 5, cw: 323, x0: 0 });
  assert.equal(at(deckAt(2000) - 15, "medium").n, 5);    // with a scrollbar
  assert.equal(at(deckAt(2000), "narrow").n, 7);
  assert.equal(at(deckAt(2000), "wide").n, 4);
  assert.deepEqual(at(deckAt(2000), "one"), { n: 1, cw: 720, x0: 473 });
  assert.equal(at(deckAt(2560), "medium").n, 7);
  assert.deepEqual([at(deckAt(1440), "narrow").n, at(deckAt(1440), "medium").n, at(deckAt(1440), "wide").n], [4, 3, 2]);
  assert.deepEqual(VD.columns(390 - 32 - 22, "wide", 12, true), { n: 1, cw: 336, x0: 0 });   // a phone: one column
  assert.deepEqual(at(500, "one"), { n: 1, cw: 500, x0: 0 });
  assert.deepEqual(at(200, "medium"), { n: 1, cw: 200, x0: 0 });
  assert.deepEqual(at(1000, "nonsense"), at(1000, "medium"));
  // Every width: the columns fill the deck (less than a pixel a column left over), none under its minimum.
  for (const d of ["narrow", "medium", "wide"]) {
    for (let w = 240; w <= 3200; w += 7) {
      const { n, cw } = at(w, d);
      const used = n * cw + (n - 1) * 12;
      assert.ok(used <= w && w - used < n, `${d} ${w}`);
      if (n > 1) assert.ok(cw >= VD.DENSITY[d].min, `${d} ${w}`);
    }
  }
});

test("masonry: each card into the shortest column, a tie goes left, no holes", () => {
  const { pos, height } = VD.masonry([100, 300, 200, 50, 80, 120], 3, 300, 12, 0);
  assert.deepEqual(pos.map((p) => p.col), [0, 1, 2, 0, 0, 2]);
  assert.deepEqual(pos.map((p) => p.y), [0, 0, 0, 112, 174, 212]);
  assert.deepEqual(pos.map((p) => p.x), [0, 312, 624, 0, 0, 624]);
  assert.equal(height, 332);
  assert.deepEqual(VD.masonry([10, 20], 1, 720, 12, 473), { pos: [{ col: 0, x: 473, y: 0 }, { col: 0, x: 473, y: 22 }], height: 42 });
  assert.deepEqual(VD.masonry([], 4, 300, 12, 0), { pos: [], height: 0 });
  // Random decks: in every column the cards stack one gap apart from the top, and the first cards of
  // the deck fill the top row left to right.
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let k = 0; k < 50; k++) {
    const n = 1 + Math.floor(rnd() * 6);
    const hs = Array.from({ length: Math.floor(rnd() * 30) }, () => 120 + Math.floor(rnd() * 600));
    const out = VD.masonry(hs, n, 300, 12, 0);
    const tops = new Array(n).fill(0);
    out.pos.forEach((p, i) => { assert.equal(p.y, tops[p.col]); tops[p.col] += hs[i] + 12; });
    out.pos.slice(0, n).forEach((p, i) => assert.equal(p.col, i));
    assert.equal(out.height, hs.length ? Math.max(...tops) - 12 : 0);
  }
});

test("restack: a card that grows keeps its column; only the cards below it in that column move", () => {
  const first = VD.masonry([100, 300, 200, 50, 80, 120], 3, 300, 12, 0);
  const cols = first.pos.map((p) => p.col);
  const grew = VD.restack([140, 300, 200, 50, 80, 120], cols, 3, 300, 12, 0);
  assert.deepEqual(grew.pos.map((p) => p.col), cols);
  assert.deepEqual(grew.pos.map((p) => p.y), [0, 0, 0, 152, 214, 212]);
  assert.equal(grew.height, 332);
  assert.equal(VD.restack([100, 400, 200, 50, 80, 120], cols, 3, 300, 12, 0).height, 400);
  // Fewer columns than before (never in practice: a width change lays out afresh): the last column takes them.
  assert.deepEqual(VD.restack([10, 10], [0, 4], 2, 300, 12, 0).pos.map((p) => p.col), [0, 1]);
});

// ── times ─────────────────────────────────────────────────────────────────
test("times are London times", () => {
  const summer = Date.parse("2026-07-01T12:00:00.000Z");
  assert.equal(VD.londonTime(summer, summer + 60000), "13:00");                 // BST
  assert.equal(VD.londonTime(NOW - 60000, NOW), "23:29");                       // GMT in December
  assert.equal(VD.londonTime(Date.parse("2026-12-12T22:00:00.000Z"), NOW), "Yesterday 22:00");
  assert.equal(VD.londonTime(Date.parse("2026-12-10T09:05:00.000Z"), NOW), "Thu 10 Dec 09:05");
  assert.equal(VD.ago(NOW - 5 * 60000, NOW), "5m ago");
  assert.equal(VD.ago(NOW - 3 * 3600000, NOW), "3h ago");
});

// ── health ────────────────────────────────────────────────────────────────
test("health: live with every lane up", () => {
  const now = Date.parse("2026-12-13T23:28:00.000Z");
  const h = VD.healthSummary(HEALTH, now);
  assert.equal(h.level, "ok");
  assert.match(h.text, /^Live · tick \dm ago · all lanes up$/);
});

test("health: a lane off, the Mac quiet, the tick stopped", () => {
  const now = Date.parse("2026-12-13T23:28:00.000Z");
  const off = { ...HEALTH, lanes: HEALTH.lanes.map((r) => r.lane === "key_flickr_key" ? { ...r, note: "Off: FLICKR_KEY is not set, so Flickr photo search is off." } : r) };
  const a = VD.healthSummary(off, now);
  assert.equal(a.level, "warn");
  assert.ok(a.down.includes("Flickr search off"));
  const late = Date.parse("2026-12-13T23:58:00.000Z");
  const b = VD.healthSummary(HEALTH, late);            // 30 min with no tick and no Mac helper
  assert.equal(b.level, "down");
  assert.ok(b.down.some((x) => x.startsWith("No tick for")));
  assert.ok(b.down.some((x) => x.startsWith("Mac photos quiet")));
  assert.equal(VD.healthSummary({ ...HEALTH, paused: true }, now).level, "down");
  assert.equal(VD.healthSummary(null, now).level, "unknown");
  const lanes = VD.healthSummary({ ...HEALTH, lanes: [...HEALTH.lanes, { lane: "results", at: HEALTH.lanes[0].at, note: "Failed: vlr.gg answered 503" }] }, now);
  assert.ok(lanes.down.includes("Results off"));
});

// ── files and parts ───────────────────────────────────────────────────────
test("file names", () => {
  const m = VD.model(byId(180), {});
  assert.equal(VD.photoName(m, 1), "pho-180-photo-1.jpg");
  assert.equal(VD.photoName(m, 2), "rrq-180-photo-2.jpg");
  assert.equal(VD.photoName(VD.model(byId(182), {}), 2), "xipto-esports-182-photo-2.jpg");
  assert.equal(VD.videoName({ id: 7, subject: "aspas" }, "video/mp4"), "aspas-7-clip.mp4");
  assert.equal(VD.slug("Kröwnz Ålesund!"), "krownz-alesund");
});

test("parts join in order and refuse a gap", () => {
  const a = { mime: "image/jpeg", parts: 3, part: 0, data: "AAAA" };
  const b = { mime: "image/jpeg", parts: 3, part: 1, data: "BBBB" };
  const c = { mime: "image/jpeg", parts: 3, part: 2, data: "CC==" };
  assert.deepEqual(VD.joinParts([c, a, b]), { mime: "image/jpeg", base64: "AAAABBBBCC==" });
  assert.throws(() => VD.joinParts([a, c]), /2 of 3/);
  const one = { mime: "video/mp4", parts: 2, part: 1, data: "QQ" };
  const two = { mime: "video/mp4", parts: 2, part: 2, data: "RR" };
  assert.equal(VD.joinParts([two, one]).base64, "QQRR");  // parts counted from 1 work too
});

// ── round 3: photo info, photo options, never "on its way", relayed quotes ──────────
const PHOTOS = {
  id: 451,
  slots: {
    "1": { kind: "photo", caption: "VCT Americas 2026 Stage 2 Day 6", credit: "Riot Flickr · VCT Americas · 25 Jul 2026",
      check: "face", subject: "BABYBAY", key: "flickr:55418500577" },
    "2": { kind: "logo", caption: "", credit: "Logo · Weibo Gaming", check: "logo", subject: "team:Weibo Gaming", key: "logo:WBG" },
  },
  subjects: ["BABYBAY", "team:Weibo Gaming"],
  options: [
    { key: "event:event-55592675451", kind: "event", subject: "event:arena", label: "Champions Shanghai arena", caption: "", credit: "Riot Flickr", check: "event" },
    { key: "flickr:3", kind: "photo", subject: "team:Weibo Gaming", label: "Team photo", caption: "Weibo Gaming", credit: "Riot Flickr", check: "caption" },
    { key: "logo:WBG", kind: "logo", subject: "team:Weibo Gaming", label: "Weibo Gaming logo", caption: "", credit: "Logo · Weibo Gaming", check: "logo" },
    { key: "flickr:1", kind: "photo", subject: "BABYBAY", label: "Stage 2 Day 6", caption: "VCT Americas 2026 Stage 2 Day 6", credit: "Riot Flickr", check: "face" },
    { key: "flickr:1", kind: "photo", subject: "BABYBAY", label: "again", caption: "", credit: "", check: "face" },
    { key: "", kind: "photo", subject: "BABYBAY", label: "no key" },
    { key: "flickr:9", kind: "photo", subject: "Zellsis", label: "someone else", caption: "", credit: "", check: "caption" },
    ...Array.from({ length: 10 }, (_, i) => ({ key: `flickr:b${i}`, kind: "photo", subject: "BABYBAY", label: `b${i}`, check: "caption" })),
  ],
};

test("photo info: each slot's kind, caption, credit and check; a missing check follows the kind", () => {
  const info = VD.photoInfoOf({ photoInfo: PHOTOS.slots });
  assert.equal(info[1].check, "face");
  assert.equal(info[1].caption, "VCT Americas 2026 Stage 2 Day 6");
  assert.equal(info[2].kind, "logo");
  assert.equal(VD.checkInfo(info[1].check).label, "Face checked");
  assert.equal(VD.checkInfo("caption").label, "Caption only");
  assert.equal(VD.photoInfoOne({ kind: "event" }).check, "event");
  assert.equal(VD.photoInfoOne({ kind: "logo", check: "bogus" }).check, "logo");
  assert.equal(VD.photoInfoOne({ kind: "nonsense", check: "nonsense" }).kind, "photo");
  assert.equal(VD.photoInfoOne({ kind: "photo" }).check, "");       // no check sent: no badge, never invented
  assert.deepEqual(VD.photoInfoOf({}), { 1: null, 2: null });       // a desk before photos3: nothing to show
  assert.deepEqual(VD.photoInfoOf({ photoInfo: { "1": "x", "2": [1] } }), { 1: null, 2: null });
  assert.equal(VD.subjectName("team:Weibo Gaming"), "Weibo Gaming");
  assert.equal(VD.subjectKind("team:Weibo Gaming"), "team");
  assert.equal(VD.subjectKind("BABYBAY"), "person");
});

test("photo options: people first, then teams with the logo first, then event frames; 8 a group; a key once", () => {
  const o = VD.photoOptions(PHOTOS);
  assert.equal(o.id, 451);
  assert.deepEqual(o.groups.map((g) => [g.kind, g.name]),
    [["person", "BABYBAY"], ["person", "Zellsis"], ["team", "Weibo Gaming"], ["event", "Event frames"]]);
  const baby = o.groups[0].options.map((x) => x.key);
  assert.equal(baby[0], "flickr:1");                     // the desk's order kept
  assert.equal(baby.length, VD.GROUP_MAX);               // 11 sent, 8 shown
  assert.equal(new Set(baby).size, baby.length);         // flickr:1 once
  assert.deepEqual(o.groups[2].options.map((x) => x.key), ["logo:WBG", "flickr:3"]);   // the logo card leads its team
  assert.equal(o.slots[2].key, "logo:WBG");
  assert.deepEqual(o.subjects, ["BABYBAY", "team:Weibo Gaming"]);
  // the library's lower-case subject reads as the card spells it
  const lower = VD.photoOptions({ id: 1, subjects: ["Sharks"], options: [{ key: "flickr:5", kind: "photo", subject: "sharks" }] });
  assert.equal(lower.groups[0].name, "Sharks");
  // nothing usable: null, so the panel says so instead of drawing an empty list
  assert.equal(VD.photoOptions({ error: "Unknown path: /board/photos/451." }), null);
  assert.equal(VD.photoOptions(null), null);
  assert.equal(VD.photoOptions([]), null);
  const empty = VD.photoOptions({ id: 5, slots: {}, options: [], subjects: ["nobody"] });
  assert.equal(empty.count, 0);
  assert.deepEqual(empty.groups, []);
  assert.deepEqual(empty.slots, { 1: null, 2: null });
});

test("option images: the key goes as one path segment", () => {
  assert.equal(VD.optPath("flickr:55418500577"), "/board/opt64/flickr%3A55418500577");
  assert.equal(VD.optPath("lp:File:Sharks 2024 (1).jpg"), "/board/opt64/lp%3AFile%3ASharks%202024%20(1).jpg");
  assert.equal(VD.optPath("logo:QT/DIG"), "/board/opt64/logo%3AQT%2FDIG");
});

test("never 'Photo on its way': a slot without bytes is quiet, and waiting notes are not shown", () => {
  for (const r of ["Photo on its way.", "Stock image on its way.", "Thumbnail on its way.", "Poster on its way from the clips lane.",
    "Looking for more photos of zekken.", "Looking for a photo of aspas.", "No image 2 for this draft.", "", null]) {
    assert.equal(VD.slotNote(r), "No photo yet", String(r));
    assert.doesNotMatch(VD.slotNote(r), /on its way/i);
  }
  assert.equal(VD.slotNote("The photo file is missing from storage."), "Photo file missing");
  assert.equal(VD.slotNote("Draft 9 not found."), "Draft gone");
  assert.equal(VD.photoNote("Photo on its way"), "");
  assert.equal(VD.photoNote("Looking for more photos of BABYBAY."), "");
  assert.equal(VD.photoNote("No photo found for MEATZN."), "No photo found for MEATZN.");
  // the live 18 Dec clip #479 said "Photo on its way": the card shows no note
  const m = VD.model({ id: 479, lane: "clips", hasVideo: true, hasImages: true, imgMsg: "Photo on its way", caption: "x" }, {});
  assert.equal(m.photoNote, "");
});

test("hold reasons read plainly", () => {
  assert.equal(VD.holdText('team "MEATZN" is not in roster_teams and the post gives no flag'),
    "No flag for MEATZN: the team is not in the desk's roster yet.");
  assert.equal(VD.holdText('held: person "TroizyVAL" is not in roster_people and the post gives no flag'),
    "No flag for TroizyVAL: not in the desk's roster yet.");
  assert.equal(VD.holdText("team is not named in the post"), "The post does not name the team.");
  assert.match(VD.holdText("copy still fails after one rewrite: copy is a close paraphrase"), /^The copy failed the desk's checks twice: copy is a close/);
  assert.equal(VD.holdText("something new"), "something new");
  const m = VD.model({ id: 478, column: "held", holdReason: 'team "MEATZN" is not in roster_teams and the post gives no flag', caption: "x" }, {});
  assert.match(m.held, /^No flag for MEATZN/);
  assert.match(m.heldRaw, /roster_teams/);
});

test("clips: the poster keeps the video's shape, and its length", () => {
  assert.equal(VD.videoShape({ w: 1280, h: 720 }), "1280 / 720");
  assert.equal(VD.videoShape({}), "");
  assert.equal(VD.videoLength({ durationMs: 40350 }), "0:40");
  assert.equal(VD.videoLength({ durationMs: 75000 }), "1:15");
  assert.equal(VD.videoLength(null), "");
});

test("relayed quotes: 'via RocketBullets' outside the copy; the copy is exactly the caption", () => {
  const caption = "🎙️ saadhak 🇦🇷 on LEVIATÁN's 2027 roster:\n\n\"I don't think so.\n\nControversial, controversial.\"\n\n[saadhak Stream, Dec 16]";
  const d = { id: 911, lane: "quotes", category: "quote", via: "xquote", viaAccount: "RocketBullets", caption,
    photoInfo: PHOTOS.slots };
  const m = VD.model(d, {});
  assert.equal(m.via, "via RocketBullets");
  assert.equal(m.lane, "quotes");
  assert.equal(m.text, caption);                           // Copy + images and Text only copy exactly this
  assert.doesNotMatch(m.text, /RocketBullets|Face checked|Caption only/);
  assert.match(m.search, /rocketbullets/);                 // but a search finds it
  assert.equal(VD.viaLabel({ via: "xquote" }), "via X");
  assert.equal(VD.viaLabel({ via: "x" }), "");             // an ordinary X post has no label
  assert.equal(VD.viaLabel({ viaAccount: "@RocketBullets" }), "via RocketBullets");
  // with a link line, the link goes above the [source] line and the label still stays out
  const linked = VD.pasteText(d, { linkLine: "Predict roster moves: polymarket.com/r/ABCD" });
  assert.match(linked, /polymarket\.com\/r\/ABCD\n\n\[saadhak Stream, Dec 16\]$/);
  assert.doesNotMatch(linked, /RocketBullets/);
});

test("the card's clock is short: today's time, a weekday this week, a date before", () => {
  const now = Date.parse("2026-12-18T12:00:00Z");
  assert.equal(VD.shortTime(Date.parse("2026-12-18T09:05:00Z"), now), "09:05");
  assert.equal(VD.shortTime(Date.parse("2026-12-17T20:44:00Z"), now), "Thu 20:44");
  assert.equal(VD.shortTime(Date.parse("2026-12-03T20:44:00Z"), now), "3 Dec");
  assert.equal(VD.shortTime(0, now), "");
});

test("a slot George set by hand says so (photoSetBy on the slot or on the row)", () => {
  const row = VD.photoInfoOf({ photoInfo: { "1": { kind: "logo", key: "logo:XLG" }, "2": { kind: "photo", photoSetBy: "george" } },
    photoSetBy: { "1": "george" } });
  assert.equal(row[1].byHand, true);
  assert.equal(row[2].byHand, true);
  assert.equal(VD.photoInfoOf({ photoInfo: { "1": { kind: "photo" } } })[1].byHand, false);
});
