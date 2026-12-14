// Behaviour checks of the deck (masonry, holds, NEW, Older, clip views) on page/dist/dev.html, in a headless
// Chrome with its own temporary profile, muted, over the DevTools protocol. No packages.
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
  ok(st.n === 5 && st.overlap === 0 && st.unplaced === 0, "2000 px Medium: 5 columns, no card over another, all placed", { n: st.n, cards: st.ids.length });

  // B. A post arrives while the pointer moves over the deck: nothing moves; it waits, the button says so.
  await js(move(190));
  const before = st.pos;
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 300));`);
  for (let i = 0; i < 6; i++) { await js(move(i % 2 ? 190 : 186)); await sleep(500); }
  st = await js(state);
  ok(st.held && st.waiting === 1 && st.ids[0] !== 210, "B. arrival while working waits", { held: st.held, waiting: st.waiting });
  ok(JSON.stringify(st.pos) === JSON.stringify(before), "B. no card moved while working");
  ok(st.pill === "1 new post", "B. the button says 1 new post", st.pill);
  // ...and slides in at the top once the pointer rests.
  await js(leave);
  let t0 = Date.now(), seenEnter = false;
  while (Date.now() - t0 < 4000) { st = await js(state); if (st.enter.includes("210")) seenEnter = true; if (st.ids[0] === 210 && seenEnter) break; await sleep(80); }
  ok(st.ids[0] === 210 && !st.held && seenEnter, "B. after the pointer rests it slides in at the top", { first: st.ids[0], ms: Date.now() - t0, seenEnter });
  await sleep(700);     // the glide and the slide-in end
  st = await js(state);
  ok(st.overlap === 0 && st.pill === "", "B. settled: no overlap, button gone", { overlap: st.overlap, pill: st.pill });

  // B2. The pointer resting on a card he reads holds the deck too (up to a minute).
  await open(2000, 1250);
  await js(move(186));
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 3500));`);
  st = await js(state);
  ok(st.held && st.ids[0] !== 210, "B2. pointer resting on a card for 3.5 s: still waits", { held: st.held });
  await js(`window.__vd.DK.pointerAt = Date.now() - 61000; await new Promise((r) => setTimeout(r, 1200));`);
  st = await js(state);
  ok(!st.held && st.ids[0] === 210, "B2. after a minute at rest it comes in", { first: st.ids[0] });

  // C. The new-posts button brings it in at once, mid-work.
  await open(2000, 1250);
  await js(move(190));
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 300));`);
  await js(move(186));
  st = await js(state);
  ok(st.held && st.pill === "1 new post", "C. held with the button showing", st.pill);
  await js(move(186) + `document.getElementById("newpill").click(); await new Promise((r) => setTimeout(r, 100));`);
  st = await js(state);
  ok(st.ids[0] === 210 && !st.held && st.pill === "", "C. pressing the button brings it in now", { first: st.ids[0] });

  // D. Scrolled into the deck: an arrival waits even with the pointer still; at the top it comes in.
  await open(1440, 900);
  await js(`window.scrollTo(0, 1400); await new Promise((r) => setTimeout(r, 200)); window.__vd.DK.scrollAt = 0;`);
  await js(`window.__mockArrive(); await new Promise((r) => setTimeout(r, 2500));`);
  st = await js(state);
  ok(st.held && st.pill === "↑ 1 new post", "D. scrolled down: it waits, the button points up", st.pill);
  await js(`window.scrollTo(0, 0); await new Promise((r) => setTimeout(r, 100));`);
  t0 = Date.now();
  while (Date.now() - t0 < 5000) { st = await js(state); if (!st.held) break; await sleep(100); }
  ok(st.ids[0] === 210 && !st.held, "D. back at the top it comes in once the page rests", { ms: Date.now() - t0 });

  // E. After a copy the board waits for him (he is posting on X) until he marks it posted.
  await open(2000, 1250);
  await js(move(190) + `document.querySelector("#grid article[data-id='190'] [data-copy]").click(); await new Promise((r) => setTimeout(r, 400));`);
  const copied = await js(`return { copied: window.__copied && window.__copied.length, dk: window.__vd.DK.copied.id };`);
  await js(leave + `window.__vd.DK.pointerAt = 0; window.__mockArrive(); await new Promise((r) => setTimeout(r, 3500));`);
  st = await js(state);
  ok(copied.dk === 190 && st.held && st.waiting === 1, "E. after a copy, an arrival waits even with the pointer away", copied);
  await js(move(190) + `document.querySelector("#grid article[data-id='190'] [data-act='posted']").click(); await new Promise((r) => setTimeout(r, 500));`);
  st = await js(state);
  ok(st.held && st.leaving.includes("190:Moved to Posted"), "E. Posted: the card stays in place, faded, while he is still there", st.leaving);
  await js(leave + `window.__vd.DK.pointerAt = 0; window.__vd.DK.acted.clear();`);
  t0 = Date.now();
  while (Date.now() - t0 < 4000) { st = await js(state); if (!st.held) break; await sleep(100); }
  await sleep(700);
  st = await js(state);
  ok(!st.held && st.ids[0] === 210 && !st.ids.includes(190) && st.overlap === 0, "E. then the deck settles: 210 in, 190 out", { ids: st.ids, overlap: st.overlap });

  // F. Holds left open end on their own.
  const w = await js(`const DK = window.__vd.DK, now = Date.now(); const out = {};
    DK.copied = { id: 0, at: 0 }; DK.acted.clear();
    DK.pointerAt = now - 3000; DK.scrollAt = 0; DK.overControl = true; out.restingOnButton = window.__vd.atWork();
    DK.pointerAt = now - 11000; out.restingLong = window.__vd.atWork();
    DK.overControl = false; DK.down = true; DK.downAt = now - 11000; out.downLong = window.__vd.atWork();
    DK.down = false; DK.pointerAt = now - 1000; out.moving = window.__vd.atWork();
    DK.hoverId = 0; DK.pointerAt = now - 3000; out.still = window.__vd.atWork();
    DK.hoverId = 186; out.restingOnCard = window.__vd.atWork(); DK.pointerAt = now - 61000; out.restingOnCardLong = window.__vd.atWork(); DK.hoverId = 0; DK.pointerAt = now - 3000;
    window.__vd.S.editing.add(186); out.editing = window.__vd.atWork();
    DK.pointerAt = now - 61000; DK.keyAt = 0; DK.downAt = 0; out.editingAway = window.__vd.atWork();
    window.__vd.S.editing.delete(186); DK.pointerAt = 0; return out;`);
  ok(w.restingOnButton && !w.restingLong && !w.downLong && w.moving && !w.still && w.restingOnCard && !w.restingOnCardLong && w.editing && !w.editingAway,
    "F. pointer on a button holds 10 s, on a card or an open edit 60 s, then the deck may move", w);
  // Another tab (X): his hand is off the board, a copy still holds it.
  const vis = await js(`const DK = window.__vd.DK; DK.hoverId = 186; DK.pointerAt = Date.now();
    Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
    const r = { away: window.__vd.atWork(), hover: DK.hoverId };
    DK.copied = { id: 186, at: Date.now() }; r.awayAfterCopy = window.__vd.atWork(); DK.copied = { id: 0, at: 0 };
    delete document.visibilityState; return r;`);
  ok(!vis.away && vis.hover === 0 && vis.awayAfterCopy, "F. on another tab the deck may settle, unless he copied", vis);

  // G. A width change lays out at once, even mid-work.
  await js(move(186));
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
  ok(clips.sort === "Most viewed* Latest" && clips.first[0] === "205K" && clips.last.at(-1) === "-", "H. Clips: Most viewed by default, highest first, no count last", clips);

  ok(errors.length === 0, "no page errors", errors);
} finally {
  console.log(fails ? `${fails} FAILED` : "ALL PASSED");
  ws.close();
  chrome.kill("SIGTERM");
  await sleep(500);
  fs.rmSync(prof, { recursive: true, force: true });
}
