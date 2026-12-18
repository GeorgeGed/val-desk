// Behaviour checks of the deck (masonry, holds, NEW, Older, clip views) and of round 3 (photo options, badges,
// never "on its way", relayed quotes) on page/dist/dev.html, in a headless Chrome with its own temporary
// profile, muted, over the DevTools protocol. No packages. The cards it works with are read from the page and
// the fixtures (the first two on the deck, the post the mock holds back, the cards whose photo options the capture
// holds, a relayed quote or a card without photos when the capture has one), so a new capture needs no edit here.
//   python3 page/build.py && node page/dev/deck_check.mjs page/dist/dev.html
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const [, , devHtml] = process.argv;
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const prof = fs.mkdtempSync(path.join(os.tmpdir(), "vd-chrome-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${prof}`, "--mute-audio",
  "--no-first-run", "--no-default-browser-check", "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });
const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  chrome.stderr.on("data", (d) => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) resolve(m[1]); });
  setTimeout(() => reject(new Error("chrome did not start")), 15000);
});
const ws = new WebSocket(wsUrl);
await new Promise((r) => ws.addEventListener("open", r, { once: true }));
let seq = 0;
const pending = new Map();
const errors = [];
ws.addEventListener("message", (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) { const { resolve, reject } = pending.get(msg.id); pending.delete(msg.id); msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result); }
  if (msg.method === "Runtime.exceptionThrown") errors.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
  if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errors.push(msg.params.args.map((a) => a.value || a.description).join(" "));
});
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = ++seq; pending.set(id, { resolve, reject }); ws.send(JSON.stringify({ id, method, params, sessionId }));
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const S = (m, p) => send(m, p, sessionId);
await S("Page.enable");
await S("Runtime.enable");
const js = async (expr) => {
  const r = await S("Runtime.evaluate", { expression: `(async () => { ${expr} })()`, awaitPromise: true, returnByValue: true });
  if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
  return r.result.value;
};
async function open(width, height) {
  await S("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  await S("Page.navigate", { url: "file://" + path.resolve(devHtml) });
  await sleep(500);
  await js(`localStorage.removeItem("vd-ui-v2");`);
  await S("Page.reload", {});
  await sleep(3000);
  await js(`window.__vd.DK.pointerAt = 0; window.__vd.DK.scrollAt = 0;`);
}
let fails = 0, skips = 0;
const ok = (cond, what, detail) => { console.log(`${cond ? "PASS" : "FAIL"}  ${what}${detail !== undefined ? "  " + JSON.stringify(detail) : ""}`); if (!cond) fails++; };
// A check the capture has nothing for (no relayed quote yet, say): said, not counted as a pass.
const skip = (what, why) => { console.log(`SKIP  ${what}  (${why})`); skips++; };
const state = `const DK = window.__vd.DK; const g = document.getElementById("grid");
  const arts = [...g.children].filter((a) => a.tagName === "ARTICLE");
  const boxes = arts.map((a) => { const r = a.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; });
  let overlap = 0; for (let i = 0; i < boxes.length; i++) for (let j = i + 1; j < boxes.length; j++) { const A = boxes[i], B = boxes[j]; if (A[0] < B[2] - 1 && B[0] < A[2] - 1 && A[1] < B[3] - 1 && B[1] < A[3] - 1) overlap++; }
  const pill = document.getElementById("newpill");
  return { ids: DK.ids.slice(), held: DK.held, waiting: DK.waiting, n: DK.cols.n, overlap,
    pos: Object.fromEntries(arts.map((a) => [a.dataset.id, a.style.translate])),
    leaving: arts.filter((a) => a.dataset.leaving).map((a) => a.dataset.id + ":" + a.dataset.leaving),
    unplaced: arts.filter((a) => !a.dataset.placed).length, pill: pill.hidden ? "" : pill.textContent,
    enter: arts.filter((a) => a.dataset.enter).map((a) => a.dataset.id) };`;
const move = (id) => `const el = document.querySelector("#grid article[data-id='${id}'] .txt") || document.querySelector("#grid article[data-id='${id}']");
  el.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, pointerType: "mouse" }));`;
const leave = `document.getElementById("deck").dispatchEvent(new PointerEvent("pointerleave", { pointerType: "mouse" }));`;

try {
  // A. Layout at 2000 px.
  await open(2000, 1250);
  let st = await js(state);
  const W = await js(`return window.__mockWaiting[0];`);           // the post that arrives
  const [A, B] = st.ids;                                            // the first two cards on the deck
  ok(W && A && B && !st.ids.includes(W), "A. the mock holds one post back", { W, A, B });
  ok(st.n === 5 && st.overlap === 0 && st.unplaced === 0, "2000 px Medium: 5 columns, no card over another, all placed", { n: st.n, cards: st.ids.length });

  // B. A post arrives while the pointer moves over the deck: nothing moves; it waits, the button says so.
  await js(move(A));
  const before = st.pos;
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 300));`);
  for (let i = 0; i < 6; i++) { await js(move(i % 2 ? A : B)); await sleep(500); }
  st = await js(state);
  ok(st.held && st.waiting === 1 && st.ids[0] !== W, "B. arrival while working waits", { held: st.held, waiting: st.waiting });
  ok(JSON.stringify(st.pos) === JSON.stringify(before), "B. no card moved while working");
  ok(st.pill === "1 new post", "B. the button says 1 new post", st.pill);
  // ...and slides in at the top once the pointer rests.
  await js(leave);
  let t0 = Date.now(), seenEnter = false;
  while (Date.now() - t0 < 4000) { st = await js(state); if (st.enter.includes(String(W))) seenEnter = true; if (st.ids[0] === W && seenEnter) break; await sleep(80); }
  ok(st.ids[0] === W && !st.held && seenEnter, "B. after the pointer rests it slides in at the top", { first: st.ids[0], ms: Date.now() - t0, seenEnter });
  await sleep(700);     // the glide and the slide-in end
  st = await js(state);
  ok(st.overlap === 0 && st.pill === "", "B. settled: no overlap, button gone", { overlap: st.overlap, pill: st.pill });

  // B2. The pointer resting on a card he reads holds the deck too (up to a minute).
  await open(2000, 1250);
  await js(move(B));
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 3500));`);
  st = await js(state);
  ok(st.held && st.ids[0] !== W, "B2. pointer resting on a card for 3.5 s: still waits", { held: st.held });
  await js(`window.__vd.DK.pointerAt = Date.now() - 61000; await new Promise((r) => setTimeout(r, 1200));`);
  st = await js(state);
  ok(!st.held && st.ids[0] === W, "B2. after a minute at rest it comes in", { first: st.ids[0] });

  // C. The new-posts button brings it in at once, mid-work.
  await open(2000, 1250);
  await js(move(A));
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 300));`);
  await js(move(B));
  st = await js(state);
  ok(st.held && st.pill === "1 new post", "C. held with the button showing", st.pill);
  await js(move(B) + `document.getElementById("newpill").click(); await new Promise((r) => setTimeout(r, 100));`);
  st = await js(state);
  ok(st.ids[0] === W && !st.held && st.pill === "", "C. pressing the button brings it in now", { first: st.ids[0] });

  // D. Scrolled into the deck: an arrival waits even with the pointer still; at the top it comes in.
  await open(1440, 900);
  await js(`window.scrollTo(0, 1400); await new Promise((r) => setTimeout(r, 200)); window.__vd.DK.scrollAt = 0;`);
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 2500));`);
  st = await js(state);
  ok(st.held && st.pill === "↑ 1 new post", "D. scrolled down: it waits, the button points up", st.pill);
  // Chrome fires scroll events with a frame, and with the Mac's display asleep frames can lag by seconds: the
  // event is sent here as a scroll sends it, so this checks the deck's timing and not the display's.
  await js(`window.scrollTo(0, 0); window.dispatchEvent(new Event("scroll")); await new Promise((r) => setTimeout(r, 100));`);
  t0 = Date.now();
  while (Date.now() - t0 < 8000) { st = await js(state); if (!st.held) break; await sleep(100); }
  ok(st.ids[0] === W && !st.held, "D. back at the top it comes in once the page rests", { ms: Date.now() - t0 });

  // E. After a copy the board waits for him (he is posting on X) until he marks it posted.
  await open(2000, 1250);
  await js(move(A) + `document.querySelector("#grid article[data-id='${A}'] [data-copy]").click(); await new Promise((r) => setTimeout(r, 400));`);
  const copied = await js(`return { copied: window.__copied && window.__copied.length, dk: window.__vd.DK.copied.id };`);
  await js(leave + `window.__vd.DK.pointerAt = 0; window.__mockArrive(); await new Promise((r) => setTimeout(r, 3500));`);
  st = await js(state);
  ok(copied.dk === A && st.held && st.waiting === 1, "E. after a copy, an arrival waits even with the pointer away", copied);
  await js(move(A) + `document.querySelector("#grid article[data-id='${A}'] [data-act='posted']").click(); await new Promise((r) => setTimeout(r, 500));`);
  st = await js(state);
  ok(st.held && st.leaving.includes(`${A}:Moved to Posted`), "E. Posted: the card stays in place, faded, while he is still there", st.leaving);
  await js(leave + `window.__vd.DK.pointerAt = 0; window.__vd.DK.acted.clear();`);
  t0 = Date.now();
  while (Date.now() - t0 < 4000) { st = await js(state); if (!st.held) break; await sleep(100); }
  await sleep(700);
  st = await js(state);
  ok(!st.held && st.ids[0] === W && !st.ids.includes(A) && st.overlap === 0, "E. then the deck settles: the new post in, the posted one out", { ids: st.ids, overlap: st.overlap });

  // F. Holds left open end on their own.
  const w = await js(`const DK = window.__vd.DK, now = Date.now(); const out = {};
    DK.copied = { id: 0, at: 0 }; DK.acted.clear();
    DK.pointerAt = now - 3000; DK.scrollAt = 0; DK.overControl = true; out.restingOnButton = window.__vd.atWork();
    DK.pointerAt = now - 11000; out.restingLong = window.__vd.atWork();
    DK.overControl = false; DK.down = true; DK.downAt = now - 11000; out.downLong = window.__vd.atWork();
    DK.down = false; DK.pointerAt = now - 1000; out.moving = window.__vd.atWork();
    DK.hoverId = 0; DK.pointerAt = now - 3000; out.still = window.__vd.atWork();
    DK.hoverId = ${B}; out.restingOnCard = window.__vd.atWork(); DK.pointerAt = now - 61000; out.restingOnCardLong = window.__vd.atWork(); DK.hoverId = 0; DK.pointerAt = now - 3000;
    window.__vd.S.editing.add(${B}); out.editing = window.__vd.atWork();
    DK.pointerAt = now - 61000; DK.keyAt = 0; DK.downAt = 0; out.editingAway = window.__vd.atWork();
    window.__vd.S.editing.delete(${B}); DK.pointerAt = 0; return out;`);
  ok(w.restingOnButton && !w.restingLong && !w.downLong && w.moving && !w.still && w.restingOnCard && !w.restingOnCardLong && w.editing && !w.editingAway,
    "F. pointer on a button holds 10 s, on a card or an open edit 60 s, then the deck may move", w);
  // Another tab (X): his hand is off the board, a copy still holds it.
  const vis = await js(`const DK = window.__vd.DK; DK.hoverId = ${B}; DK.pointerAt = Date.now();
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    const r = { away: window.__vd.atWork(), hover: DK.hoverId };
    DK.copied = { id: ${B}, at: Date.now() }; r.awayAfterCopy = window.__vd.atWork(); DK.copied = { id: 0, at: 0 };
    delete document.visibilityState; return r;`);
  ok(!vis.away && vis.hover === 0 && vis.awayAfterCopy, "F. on another tab the deck may settle, unless he copied", vis);

  // G. A width change lays out at once, even mid-work.
  await js(move(B));
  await S("Emulation.setDeviceMetricsOverride", { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
  await sleep(400);
  st = await js(state);
  ok(st.n === 3 && st.overlap === 0, "G. 1440 px: 3 columns at once", { n: st.n });
  await S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(400);
  st = await js(state);
  ok(st.n === 1 && st.overlap === 0, "G. 390 px: 1 column", { n: st.n });

  // H. Width presets and the clips sort.
  await open(2000, 1250);
  const presets = await js(`const out = {}; for (const d of ["narrow", "medium", "wide", "one"]) {
      document.querySelector('#size [data-v="' + d + '"]').click(); await new Promise((r) => setTimeout(r, 150));
      out[d] = window.__vd.DK.cols.n + "x" + window.__vd.DK.cols.cw; } return out;`);
  ok(presets.narrow === "7x227" && presets.medium === "5x323" && presets.wide === "4x407" && presets.one === "1x720", "H. Narrow 7, Medium 5, Wide 4, One 1 at 2000 px", presets);
  const clips = await js(`[...document.querySelectorAll("#lanetabs button")].find((b) => b.dataset.lane === "clips").click();
    await new Promise((r) => setTimeout(r, 400));
    const arts = () => [...document.querySelectorAll("#grid article")];
    const views = () => arts().filter((a) => a.dataset.held !== "true").map((a) => (a.querySelector(".vstats b") || {}).textContent || "-");
    const out = { sort: [...document.querySelectorAll("#sort button")].map((b) => b.textContent + (b.getAttribute("aria-pressed") === "true" ? "*" : "")).join(" "), first: views().slice(0, 6), last: views().slice(-3),
      order: arts().map((a) => (a.dataset.held === "true" ? "H" : "r")).join(""),
      line: document.querySelector("#grid .vstats").textContent.replace(/\\s+/g, " ").trim() };
    document.querySelector('#sort [data-v="event"]').click(); await new Promise((r) => setTimeout(r, 300));
    out.latestFirst = [...document.querySelectorAll("#grid article")].slice(0, 3).map((a) => a.querySelector(".age").textContent);
    return out;`);
  const num = (v) => (v === "-" ? -1 : parseFloat(v) * ({ K: 1e3, M: 1e6, B: 1e9 }[v.slice(-1)] || 1));
  const desc = clips.first.every((v, i, a) => i === 0 || num(a[i - 1]) >= num(v));
  ok(clips.sort === "Most viewed* Latest" && desc && clips.last.at(-1) === "-" && !/Hr/.test(clips.order),
    "H. Clips: Most viewed by default, highest first, no count last, held clips after the rest", clips);

  // I. Round 3. Never "on its way" (contract 2), on any tab.
  await open(1440, 900);
  const said = await js(`const out = {}; for (const lane of ["news", "clips", "quotes"]) {
      location.hash = lane; await new Promise((r) => setTimeout(r, 1500));
      out[lane] = (document.body.innerText.match(/on its way|looking for (more )?photos/gi) || []).length; } return out;`);
  ok(!said.news && !said.clips && !said.quotes, "I. no card says a photo is on its way", said);
  // The Photos panel on the cards whose options the capture holds (page/dev/capture_board.py, window.__mockPhotoIds):
  // P offers a player's photos, a team logo and event frames, Q is another. Checks and options are the desk's own.
  const cap = await js(`const F = window.__FIX, ids = window.__mockPhotoIds || [];
    const rows = Object.values(F.live ? F.live.lanes : {}).flatMap((f) => f.drafts);
    const answer = (id) => (F.livePhotos && F.livePhotos.answers[id]) || { subjects: [] };
    return { P: ids[0], Q: ids[1], info: ids[0] ? (rows.find((d) => d.id === ids[0]) || {}).photoInfo || {} : {},
      names: answer(ids[0]).subjects.map((s) => s.replace(/^(team|event):\\s*/i, "")),
      groupsQ: ids[1] ? window.VD.photoOptions(answer(ids[1])).groups.length : 0 };`);
  const { P, Q } = cap;
  ok(P && Q, "I. the capture holds the photo options of two cards or more", { P, Q });
  const LABEL = { face: "Face checked", caption: "Caption only", logo: "Logo", event: "Event" };
  const want2 = LABEL[(cap.info["2"] || {}).check] || "";
  // A photo opens its options: the two photos with their checks, then people, teams (logo first), event frames.
  // Its thumbs as they stand at 2.5 s (before the desk is asked again for the ones it had not made) and once they
  // settle; "No preview" must never show (George, 18 Dec 2026, #520).
  let pp = await js(`location.hash = "news"; await new Promise((r) => setTimeout(r, 900));
    const shot = document.querySelector("#grid article[data-id='${P}'] .shot[data-slot='2']");
    const badge = (shot.querySelector(".ck") || {}).textContent || "";
    window.__optAsks.length = 0;
    const p = document.getElementById("pp");
    const states = () => Object.fromEntries([...p.querySelectorAll(".ppthumb[data-opt]")].map((b) => [b.dataset.opt, b.dataset.state]));
    let most = 0, noPreview = 0;
    const t = setInterval(() => { most = Math.max(most, window.__vd.active); if (/no preview/i.test(p.textContent)) noPreview++; }, 5);
    shot.click(); await new Promise((r) => setTimeout(r, 2500));
    const early = states();
    for (let i = 0; i < 60 && Object.values(states()).some((s) => s !== "ok" && s !== "error"); i++) await new Promise((r) => setTimeout(r, 250));
    clearInterval(t);
    return { open: !p.hidden, badge, focusIn: p.contains(document.activeElement), most, noPreview, early, late: states(),
      asks: window.__optAsks.slice(), stuck: window.__mockStuck, gone: window.__mockGone,
      notMade: ((window.__FIX.livePhotos.answers[${P}] || {}).options || []).map((o) => o.key)
        .filter((k) => /not downloaded/i.test(window.__FIX.livePhotos.missing[k] || "") && k !== window.__mockGone),
      lead: p.querySelector(".ppslot[data-lead] .ppn").textContent,
      counts: [...p.querySelectorAll(".ppgroup")].map((g) => [Number(g.querySelector("h3 .n").textContent), g.querySelectorAll(".pptile").length]),
      groups: [...p.querySelectorAll(".ppgroup")].map((g) => ({ name: g.getAttribute("aria-label"),
        kind: (g.querySelector("h3 > span:not(.n)") || {}).textContent || "event",
        first: (g.querySelector(".ppthumb") || { dataset: {} }).dataset.kind, logo: !!g.querySelector(".ppthumb[data-kind='logo']") })),
      tiles: p.querySelectorAll(".pptile").length };`);
  ok(pp.open && pp.focusIn && pp.badge === want2 && /^Photo 2/.test(pp.lead),
    "I. clicking photo 2 opens the options, photo 2 leads, focus inside; its badge is the desk's check", { badge: pp.badge, want: want2, lead: pp.lead });
  const rank = pp.groups.map((g) => ({ Player: 0, Team: 1, event: 2 })[g.kind]);
  ok(rank.every((k, i) => !i || rank[i - 1] <= k) && [0, 1, 2].every((k) => rank.includes(k))
    && pp.groups.every((g) => g.kind === "event" || cap.names.includes(g.name)) && pp.groups.every((g) => !g.logo || g.first === "logo"),
    "I. people, then teams with the logo first, then event frames, named as on the card", pp.groups.map((g) => `${g.kind}:${g.name}`));
  const late = Object.values(pp.late);
  ok(pp.most <= 3 && pp.tiles > 0 && late.length === pp.tiles && late.every((v) => v === "ok"),
    "I. option thumbs loaded, never more than 3 at a time", { most: pp.most, tiles: pp.tiles, late: late.join(",") });
  // The options the capture had no thumb for (the desk makes them when asked): loading, then asked again past the
  // cache and in; never "No preview". One the face rails refused leaves the panel; a "missing" an older desk gave,
  // kept by the platform, is asked past at once (the tiles stuck since 18 Dec 2026).
  const asksOf = (k) => pp.asks.filter((a) => a.key === k && a.part === 0).map((a) => a.from + (a.refresh ? "+refresh" : ""));
  const made = pp.notMade;
  ok(made.length > 0 && made.every((k) => pp.early[k] === "loading" && pp.late[k] === "ok" && asksOf(k).join() === "desk,desk+refresh") && pp.noPreview === 0,
    "I. a thumb the desk had not made shows as loading, never \"No preview\", and comes in when asked again", { made: made.length, asks: made.map(asksOf)[0], noPreview: pp.noPreview });
  ok(pp.gone && !(pp.gone in pp.late) && asksOf(pp.gone).join() === "desk" && pp.counts.every(([n, t]) => n === t),
    "I. a photo the desk says can never show leaves the panel, and the group counts what is left", { gone: pp.gone, asks: asksOf(pp.gone), counts: pp.counts });
  ok(pp.stuck && pp.early[pp.stuck] === "ok" && asksOf(pp.stuck).join() === "cache,desk+refresh",
    "I. a \"missing\" the platform kept from an older desk is asked past at once, and the thumb shows", { key: pp.stuck, early: pp.early[pp.stuck], asks: asksOf(pp.stuck) });
  // One click sets photo 1 to the team's logo card: the card and the panel show it at once.
  pp = await js(`const p = document.getElementById("pp");
    const btn = p.querySelector("button[data-set='1'][data-key^='logo:']:not([disabled])");
    if (!btn) return { none: true };
    const key = btn.dataset.key, shot = (s) => document.querySelector("#grid article[data-id='${P}'] .shot[data-slot='" + s + "']");
    const was = shot(1).dataset.img;
    btn.click(); await new Promise((r) => setTimeout(r, 1500));
    const b = p.querySelector("button[data-set='1'][data-key='" + key + "']");
    return { key, was, now: shot(1).dataset.img, cardState: shot(1).dataset.state, cardBadge: (shot(1).querySelector(".ck") || {}).textContent,
      two: (shot(2).querySelector(".ck") || {}).textContent || "", slot1: p.querySelector(".ppslot .ppn").textContent,
      picked: /You picked this one/.test(p.querySelector(".ppslot").textContent),
      inOne: b.textContent.trim(), disabled: b.disabled, toast: document.getElementById("toast").textContent };`);
  const imgV = (img) => Number(String(img || "").split(".").pop());
  ok(!pp.none && pp.cardBadge === "Logo" && imgV(pp.now) === imgV(pp.was) + 1 && pp.cardState === "ok" && /Logo/.test(pp.slot1) && pp.inOne === "In 1" && pp.disabled,
    "I. Photo 1 set to the team's logo card: on the card (new image version) and in the panel", pp);
  ok(pp.picked, "I. the panel still says \"You picked this one.\" once it has read the options again", { picked: pp.picked });
  // Swap: photo 1 and photo 2 trade places.
  const two = pp.two;
  pp = await js(`const p = document.getElementById("pp"); p.querySelector("button[data-swap]").click();
    await new Promise((r) => setTimeout(r, 1500));
    const card = document.querySelector("#grid article[data-id='${P}']");
    return { one: (card.querySelector(".shot[data-slot='1'] .ck") || {}).textContent || "", two: (card.querySelector(".shot[data-slot='2'] .ck") || {}).textContent || "",
      picked: [...p.querySelectorAll(".ppslot")].map((f) => /You picked this one/.test(f.textContent)) };`);
  ok(two && pp.one === two && pp.two === "Logo" && pp.picked.join() === "true,true",
    "I. Swap photos: the logo moves to photo 2, and both photos are George's", { before: { one: "Logo", two }, after: pp });
  // Keyboard: Tab stays inside, Escape closes and gives focus back to the photo.
  pp = await js(`const p = document.getElementById("pp"); const out = { inside: 0 };
    for (let i = 0; i < 40; i++) { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
      if (p.contains(document.activeElement)) out.inside++; }
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await new Promise((r) => setTimeout(r, 300));
    out.closed = p.hidden; out.back = document.activeElement && document.activeElement.matches("#grid article[data-id='${P}'] .shot[data-slot='2']");
    return out;`);
  ok(pp.inside === 40 && pp.closed && pp.back, "I. Tab stays in the panel; Escape closes it and focus is back on the photo", pp);
  // The deck holds still behind the panel: an arrival waits until it closes.
  st = await js(`window.__vd.DK.pointerAt = 0; document.querySelector("#grid article[data-id='${Q}'] .shot").click();
    await new Promise((r) => setTimeout(r, 400)); window.__mockArrive(); await new Promise((r) => setTimeout(r, 3000));
    const s = { held: window.__vd.DK.held, atWork: window.__vd.atWork(),
      own: [...document.querySelectorAll("#pp .pptile[data-now]")].map((t) => t.querySelector(".ppthumb").dataset.state) }; return s;`);
  ok(st.held && st.atWork, "I. an arrival waits while the photo options are open", st);
  if (!st.own.length) skip("I. a photo the card already shows has its preview among the options", "no option of the card is in a slot");
  else ok(st.own.every((s) => s === "ok"), "I. a photo the card already shows has its preview among the options", { card: Q, own: st.own });
  await js(`document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));`);
  // A thumb the desk still has not made after the panel's last ask leaves the panel (its waits cut to 0.2 s here),
  // and the next opening asks for it again.
  const held = await js(`const F = window.__FIX.livePhotos, k = ((F.answers[${Q}] || {}).options || []).map((o) => o.key)
      .find((x) => /not downloaded/i.test(F.missing[x] || ""));
    if (!k) return { none: true };
    const W = window.__vd.OPT_WAIT, was = W.slice(); W.splice(0, W.length, 200, 200);
    window.__mockOptHold.add(k);
    const p = document.getElementById("pp"), sel = '.ppthumb[data-opt="' + CSS.escape(k) + '"]';
    document.querySelector("#grid article[data-id='${Q}'] .shot").click();
    let shown = false;
    for (let i = 0; i < 40; i++) { await new Promise((r) => setTimeout(r, 150)); if (p.querySelector(sel)) shown = true; else if (shown) break; }
    const out = { key: k, shown, after: !!p.querySelector(sel), noPreview: /no preview/i.test(p.textContent) };
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    W.splice(0, W.length, ...was); window.__mockOptHold.delete(k);
    await new Promise((r) => setTimeout(r, 200));
    document.querySelector("#grid article[data-id='${Q}'] .shot").click();
    for (let i = 0; i < 30 && !(p.querySelector(sel) && p.querySelector(sel).dataset.state === "ok"); i++) await new Promise((r) => setTimeout(r, 150));
    out.again = (p.querySelector(sel) || { dataset: {} }).dataset.state || "absent";
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    return out;`);
  if (held.none) skip("I. a thumb still not made after the last ask leaves the panel; the next opening asks again", "the capture has no option without a thumb");
  else ok(held.shown && !held.after && !held.noPreview && held.again === "ok",
    "I. a thumb still not made after the last ask leaves the panel; the next opening asks again", held);
  // A relayed quote (contract 6): "via <account>" on the card in the Quotes tab. The capture may hold none yet.
  const rq = await js(`location.hash = "quotes"; await new Promise((r) => setTimeout(r, 1200));
    const card = [...document.querySelectorAll("#grid article")].find((a) => a.querySelector(".via"));
    if (!card) return { none: true };
    const d = Object.values(window.__FIX.live.lanes).flatMap((f) => f.drafts).find((x) => String(x.id) === card.dataset.id) || {};
    return { id: card.dataset.id, via: card.querySelector(".via").textContent, want: d.viaAccount ? "via " + String(d.viaAccount).replace(/^@/, "") : "via X" };`);
  if (rq.none) skip("I. relayed quotes sit in the Quotes tab, labelled via the aggregator", "the capture holds no relayed quote");
  else ok(rq.via === rq.want, "I. relayed quotes sit in the Quotes tab, labelled via the aggregator", rq);
  // Text only and Copy + images copy exactly the copy: never a badge, nor the via label (on the relayed quote, else on Q).
  const C = rq.none ? Q : Number(rq.id);
  const cp = await js(`location.hash = "${rq.none ? "news" : "quotes"}"; await new Promise((r) => setTimeout(r, 1200));
    const card = () => document.querySelector("#grid article[data-id='${C}']");
    window.__copied.length = 0;
    card().querySelector("[data-copy]").click(); await new Promise((r) => setTimeout(r, 900));
    card().querySelector("[data-grab]").click(); await new Promise((r) => setTimeout(r, 2500));
    return { copies: window.__copied.slice(), quote: card().querySelector(".quote").textContent,
      marks: [...card().querySelectorAll(".ck, .via")].map((b) => b.textContent) };`);
  ok(cp.copies.length === 2 && cp.marks.length > 0 && cp.copies.every((c) => c === cp.quote && cp.marks.filter((m) => /\s/.test(m)).every((m) => !c.includes(m))),
    "I. Text only and Copy + images copy exactly the copy, never a badge or the via label", { card: C, copies: cp.copies.length, marks: cp.marks });
  // A slot without bytes (a card held with no photo) is a quiet "Choose a photo". The capture may hold none.
  const ph = await js(`const rows = Object.values(window.__FIX.live.lanes).flatMap((f) => f.drafts);
    const d = rows.find((x) => !x.hasImages && !x.hasVideo && !["posted", "skipped", "duplicate"].includes(x.column));
    if (!d) return { none: true };
    location.hash = window.VD.laneOf(d); await new Promise((r) => setTimeout(r, 1200));
    const shot = document.querySelector("#grid article[data-id='" + d.id + "'] .shot[data-slot='1']");
    return { id: d.id, lane: window.VD.laneOf(d), placeholder: shot ? shot.dataset.state + ":" + shot.textContent.trim() : "not on the deck" };`);
  if (ph.none) skip("I. a slot without bytes is a quiet 'Choose a photo'", "every card in the capture has its photos");
  else ok(ph.placeholder === "missing:Choose a photo", "I. a slot without bytes is a quiet 'Choose a photo'", ph);
  // An engine without the photo paths (before round 3, or the val-desk-00016 rollback): the panel says so, and the
  // two photos still open full size.
  const pre = await js(`window.__mockFlags.add("nophotos"); location.hash = "news"; await new Promise((r) => setTimeout(r, 900));
    document.querySelector("#grid article[data-id='${Q}'] .shot").click(); await new Promise((r) => setTimeout(r, 1200));
    const p = document.getElementById("pp"); const out = { text: p.querySelector(".ppstate").textContent, swap: !!p.querySelector("[data-swap]") };
    p.querySelector(".ppshot").click(); await new Promise((r) => setTimeout(r, 900));
    out.lb = !document.getElementById("lb").hidden; out.lbcap = document.getElementById("lbcap").textContent;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await new Promise((r) => setTimeout(r, 200));
    out.panelStill = !p.hidden;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await new Promise((r) => setTimeout(r, 200));
    window.__mockFlags.delete("nophotos"); return out;`);
  ok(/not on the desk yet/.test(pre.text) && !pre.swap && pre.lb && /^Photo 1/.test(pre.lbcap) && pre.panelStill,
    "I. no /board/photos on the desk: the panel says so; a photo opens full size above it; Escape closes that first", pre);
  // An error, then Try again.
  const err = await js(`window.__mockFlags.add("optfail");
    document.querySelector("#grid article[data-id='${Q}'] .shot").click(); await new Promise((r) => setTimeout(r, 1200));
    const p = document.getElementById("pp"); const out = { err: p.querySelector(".ppstate").textContent };
    p.querySelector("[data-ppretry]").click(); await new Promise((r) => setTimeout(r, 1500));
    out.groups = p.querySelectorAll(".ppgroup").length;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); window.__mockFlags.delete("optfail"); return out;`);
  ok(err.groups > 0 && err.groups === cap.groupsQ && /did not answer|desk/i.test(err.err), "I. an error says so, and Try again loads the options", { ...err, want: cap.groupsQ });
  // A phone: the panel fills the screen, nothing wider than it.
  await S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(400);
  const phone = await js(`document.querySelector("#grid article[data-id='${Q}'] .shot").click(); await new Promise((r) => setTimeout(r, 1500));
    const sh = document.querySelector("#pp .ppsheet").getBoundingClientRect();
    const tile = document.querySelector("#pp .pptile button").getBoundingClientRect();
    const out = { w: Math.round(sh.width), vw: innerWidth, docW: document.documentElement.scrollWidth, wide: document.querySelector("#pp .ppbody").scrollWidth <= document.querySelector("#pp .ppbody").clientWidth, btnH: Math.round(tile.height) };
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); return out;`);
  ok(phone.w === phone.vw && phone.wide && phone.docW === phone.vw && phone.btnH >= 40, "I. 390 px: the panel is the screen, nothing overflows, buttons 40 px+", phone);

  ok(errors.length === 0, "no page errors", errors);
} finally {
  console.log((fails ? `${fails} FAILED` : "ALL PASSED") + (skips ? `, ${skips} skipped (nothing in the capture for them)` : ""));
  ws.close();
  chrome.kill("SIGTERM");
  await sleep(500);
  fs.rmSync(prof, { recursive: true, force: true });
}
