// Behaviour checks of the deck (masonry, holds, NEW, Older, clip views) and of round 3 (photo options, badges,
// never "on its way", relayed quotes) on page/dist/dev.html, in a headless Chrome with its own temporary
// profile, muted, over the DevTools protocol. No packages. The cards it works with are read from the page
// (the first two on the deck, and the post the mock holds back), so a new capture needs no edit here.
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
let fails = 0;
const ok = (cond, what, detail) => { console.log(`${cond ? "PASS" : "FAIL"}  ${what}${detail !== undefined ? "  " + JSON.stringify(detail) : ""}`); if (!cond) fails++; };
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
    const views = () => [...document.querySelectorAll("#grid article")].map((a) => (a.querySelector(".vstats b") || {}).textContent || "-");
    const out = { sort: [...document.querySelectorAll("#sort button")].map((b) => b.textContent + (b.getAttribute("aria-pressed") === "true" ? "*" : "")).join(" "), first: views().slice(0, 6), last: views().slice(-3),
      line: document.querySelector("#grid .vstats").textContent.replace(/\\s+/g, " ").trim() };
    document.querySelector('#sort [data-v="event"]').click(); await new Promise((r) => setTimeout(r, 300));
    out.latestFirst = [...document.querySelectorAll("#grid article")].slice(0, 3).map((a) => a.querySelector(".age").textContent);
    return out;`);
  const num = (v) => (v === "-" ? -1 : parseFloat(v) * ({ K: 1e3, M: 1e6, B: 1e9 }[v.slice(-1)] || 1));
  const desc = clips.first.every((v, i, a) => i === 0 || num(a[i - 1]) >= num(v));
  ok(clips.sort === "Most viewed* Latest" && desc && clips.last.at(-1) === "-", "H. Clips: Most viewed by default, highest first, no count last", clips);

  // I. Round 3. Never "on its way" (contract 2), on any tab.
  await open(1440, 900);
  const said = await js(`const out = {}; for (const lane of ["news", "clips", "quotes"]) {
      location.hash = lane; await new Promise((r) => setTimeout(r, 1500));
      out[lane] = (document.body.innerText.match(/on its way|looking for (more )?photos/gi) || []).length; } return out;`);
  ok(!said.news && !said.clips && !said.quotes, "I. no card says a photo is on its way", said);
  // A photo opens its options: the two photos with their checks, then people, teams (logo first), event frames.
  let pp = await js(`location.hash = "news"; await new Promise((r) => setTimeout(r, 900));
    const shot = document.querySelector("#grid article[data-id='473'] .shot[data-slot='2']");
    const badge = shot.querySelector(".ck").textContent;
    let most = 0; const t = setInterval(() => { most = Math.max(most, window.__vd.active); }, 5);
    shot.click(); await new Promise((r) => setTimeout(r, 2500)); clearInterval(t);
    const p = document.getElementById("pp");
    return { open: !p.hidden, badge, focusIn: p.contains(document.activeElement), most,
      lead: p.querySelector(".ppslot[data-lead] .ppn").textContent, groups: [...p.querySelectorAll(".ppgroup h3")].map((h) => h.firstChild.textContent.trim()),
      firstTeamTile: (p.querySelectorAll(".ppgroup")[1].querySelector(".pplabel") || {}).textContent,
      thumbs: [...p.querySelectorAll(".ppthumb")].map((b) => b.dataset.state).join(""), checks: [...p.querySelectorAll(".ppn b")].map((b) => b.textContent) };`);
  ok(pp.open && pp.focusIn && pp.badge === "Caption only" && /^Photo 2/.test(pp.lead), "I. clicking photo 2 opens the options, photo 2 leads, focus inside", pp);
  ok(JSON.stringify(pp.groups) === JSON.stringify(["Sharks", "Xi Lai Gaming", "Event frames"]) && pp.firstTeamTile === "Xi Lai Gaming logo",
    "I. people, then teams with the logo first, then event frames", pp.groups);
  ok(pp.most <= 3 && !/loading|queued/.test(pp.thumbs), "I. option thumbs loaded, never more than 3 at a time", { most: pp.most });
  // One click sets photo 1 to the team's logo card: the card and the panel show it at once.
  pp = await js(`const p = document.getElementById("pp");
    const was = document.querySelector("#grid article[data-id='473'] .shot[data-slot='1']").dataset.img;
    p.querySelector("button[data-set='1'][data-key='logo:XLG']").click(); await new Promise((r) => setTimeout(r, 1500));
    const card = document.querySelector("#grid article[data-id='473']");
    const now = card.querySelector(".shot[data-slot='1']").dataset.img;
    return { cardBadge: card.querySelector(".shot[data-slot='1'] .ck").textContent, was, now,
      newer: Number(now.split(".").pop()) === Number(was.split(".").pop()) + 1, cardState: card.querySelector(".shot[data-slot='1']").dataset.state,
      slot1: p.querySelector(".ppslot .ppn").textContent, inOne: p.querySelector("button[data-set='1'][data-key='logo:XLG']").textContent.trim(),
      disabled: p.querySelector("button[data-set='1'][data-key='logo:XLG']").disabled, toast: document.getElementById("toast").textContent };`);
  ok(pp.cardBadge === "Logo" && pp.newer && pp.cardState === "ok" && /Logo/.test(pp.slot1) && pp.inOne === "In 1" && pp.disabled,
    "I. Photo 1 set to the logo: on the card (new image version) and in the panel", pp);
  // Swap: photo 1 and photo 2 trade places.
  pp = await js(`const p = document.getElementById("pp"); p.querySelector("button[data-swap]").click();
    await new Promise((r) => setTimeout(r, 1500));
    const card = document.querySelector("#grid article[data-id='473']");
    return { one: card.querySelector(".shot[data-slot='1'] .ck").textContent, two: card.querySelector(".shot[data-slot='2'] .ck").textContent };`);
  ok(pp.one === "Caption only" && pp.two === "Logo", "I. Swap photos: the logo moves to photo 2", pp);
  // Keyboard: Tab stays inside, Escape closes and gives focus back to the photo.
  pp = await js(`const p = document.getElementById("pp"); const out = { inside: 0 };
    for (let i = 0; i < 40; i++) { document.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true }));
      if (p.contains(document.activeElement)) out.inside++; }
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await new Promise((r) => setTimeout(r, 300));
    out.closed = p.hidden; out.back = document.activeElement && document.activeElement.matches("#grid article[data-id='473'] .shot[data-slot='2']");
    return out;`);
  ok(pp.inside === 40 && pp.closed && pp.back, "I. Tab stays in the panel; Escape closes it and focus is back on the photo", pp);
  // The deck holds still behind the panel: an arrival waits until it closes.
  st = await js(`window.__vd.DK.pointerAt = 0; document.querySelector("#grid article[data-id='451'] .shot").click();
    await new Promise((r) => setTimeout(r, 400)); window.__mockArrive(); await new Promise((r) => setTimeout(r, 3000));
    const s = { held: window.__vd.DK.held, atWork: window.__vd.atWork() }; return s;`);
  ok(st.held && st.atWork, "I. an arrival waits while the photo options are open", st);
  await js(`document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));`);
  // A relayed quote: "via RocketBullets" on the card, never in what Copy + images or Text only copies.
  const rq = await js(`location.hash = "quotes"; await new Promise((r) => setTimeout(r, 1200));
    const first = document.querySelector("#grid article");
    const card = () => document.querySelector("#grid article[data-id='911']");
    window.__copied.length = 0;
    card().querySelector("[data-copy]").click(); await new Promise((r) => setTimeout(r, 900));
    card().querySelector("[data-grab]").click(); await new Promise((r) => setTimeout(r, 2500));
    const ph = document.querySelector("#grid article[data-id='912'] .shot[data-slot='1']");
    return { first: first.dataset.id, via: (card().querySelector(".via") || {}).textContent, copies: window.__copied.slice(),
      quote: card().querySelector(".quote").textContent, saved: (window.__saved || []).map((x) => x.filename),
      placeholder: ph.dataset.state + ":" + ph.textContent.trim() };`);
  ok(["911", "912"].includes(rq.first) && rq.via === "via RocketBullets", "I. relayed quotes lead the Quotes tab, labelled via RocketBullets", { first: rq.first, via: rq.via });
  ok(rq.copies.length === 2 && rq.copies.every((c) => c === rq.quote && !/RocketBullets|Face checked|Caption only/.test(c)),
    "I. Text only and Copy + images copy exactly the copy, never the label or a badge", { copies: rq.copies.length });
  ok(rq.placeholder === "missing:Choose a photo", "I. a slot without bytes is a quiet 'Choose a photo'", rq.placeholder);
  // Before photos3 merges: the panel says so, and the two photos still open full size.
  const pre = await js(`window.__mockFlags.add("nophotos"); location.hash = "news"; await new Promise((r) => setTimeout(r, 900));
    document.querySelector("#grid article[data-id='451'] .shot").click(); await new Promise((r) => setTimeout(r, 1200));
    const p = document.getElementById("pp"); const out = { text: p.querySelector(".ppstate").textContent, swap: !!p.querySelector("[data-swap]") };
    p.querySelector(".ppshot").click(); await new Promise((r) => setTimeout(r, 900));
    out.lb = !document.getElementById("lb").hidden; out.lbcap = document.getElementById("lbcap").textContent;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await new Promise((r) => setTimeout(r, 200));
    out.panelStill = !p.hidden;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); await new Promise((r) => setTimeout(r, 200));
    window.__mockFlags.delete("nophotos"); return out;`);
  ok(/not on the desk yet/.test(pre.text) && !pre.swap && pre.lb && /^Photo 1/.test(pre.lbcap) && pre.panelStill,
    "I. no /board/photos yet: the panel says so; a photo opens full size above it; Escape closes that first", pre);
  // An error, then Try again.
  const err = await js(`window.__mockFlags.add("optfail");
    document.querySelector("#grid article[data-id='451'] .shot").click(); await new Promise((r) => setTimeout(r, 1200));
    const p = document.getElementById("pp"); const out = { err: p.querySelector(".ppstate").textContent };
    p.querySelector("[data-ppretry]").click(); await new Promise((r) => setTimeout(r, 1500));
    out.groups = p.querySelectorAll(".ppgroup").length;
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); window.__mockFlags.delete("optfail"); return out;`);
  ok(err.groups === 3 && /did not answer|desk/i.test(err.err), "I. an error says so, and Try again loads the options", err);
  // A phone: the panel fills the screen, nothing wider than it.
  await S("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
  await sleep(400);
  const phone = await js(`document.querySelector("#grid article[data-id='451'] .shot").click(); await new Promise((r) => setTimeout(r, 1500));
    const sh = document.querySelector("#pp .ppsheet").getBoundingClientRect();
    const tile = document.querySelector("#pp .pptile button").getBoundingClientRect();
    const out = { w: Math.round(sh.width), vw: innerWidth, docW: document.documentElement.scrollWidth, wide: document.querySelector("#pp .ppbody").scrollWidth <= document.querySelector("#pp .ppbody").clientWidth, btnH: Math.round(tile.height) };
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true })); return out;`);
  ok(phone.w === phone.vw && phone.wide && phone.docW === phone.vw && phone.btnH >= 40, "I. 390 px: the panel is the screen, nothing overflows, buttons 40 px+", phone);

  ok(errors.length === 0, "no page errors", errors);
} finally {
  console.log(fails ? `${fails} FAILED` : "ALL PASSED");
  ws.close();
  chrome.kill("SIGTERM");
  await sleep(500);
  fs.rmSync(prof, { recursive: true, force: true });
}
