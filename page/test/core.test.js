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
test("model: lane, event time, sources, new mark", () => {
  const seenAt = Date.parse("2026-12-13T22:50:00.000Z");
  const m = VD.model(byId(182), { now: NOW, seenAt, local: new Map() });
  assert.equal(m.lane, "news");
  assert.equal(m.laneLabel, "News");
  assert.equal(m.eventAt, Date.parse("2026-12-13T10:16:09.000Z"));
  assert.deepEqual(m.sources, [{ who: "VALO2ASIA", lane: "x", url: "https://x.com/VALO2ASIA/status/2132056978042307052" }]);
  assert.equal(m.isNew, false);                         // drafted 22:45, before George last looked
  const fresh = VD.model({ ...byId(182), createdAt: "2026-12-13T23:00:00.000Z" }, { seenAt });
  assert.equal(fresh.isNew, true);
  const skipped = VD.model({ ...byId(185), createdAt: "2026-12-13T23:20:00.000Z" }, { seenAt });
  assert.equal(skipped.isNew, false);                   // a skipped lead is never "new"
  assert.equal(VD.model(byId(182), {}).isNew, false);   // first visit: nothing is new
  const copied = VD.model({ ...byId(182), createdAt: "2026-12-13T23:00:00.000Z", copiedAt: "2026-12-13T23:01:00.000Z" }, { seenAt });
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
  const ms = [182, 181, 180].map((id) => VD.model(byId(id), {}));
  assert.deepEqual(VD.sortModels(ms, "event").map((m) => m.id), [181, 182, 180]);
  const a = VD.model({ ...byId(182), createdAt: "2026-12-13T23:10:00.000Z" }, {});
  assert.deepEqual(VD.sortModels([ms[1], a], "arrived").map((m) => m.id), [182, 181]);
});

test("counts per lane", () => {
  const seenAt = Date.parse("2026-12-13T22:44:00.000Z");
  const ms = FEED.drafts.map((d) => VD.model(d, { seenAt }));
  const c = VD.laneCounts(ms, NOW);
  assert.equal(c.news.todo, 3);                         // 181, 182 ready; 180 held
  assert.equal(c.news.skipped, 3);                      // 183 duplicate, 184 and 185 skipped
  assert.equal(c.quotes.todo, 179);
  assert.equal(c.results.todo, 0);
  assert.ok(c.quotes.fresh > 0);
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
