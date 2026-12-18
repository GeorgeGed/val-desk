// The round-3 audit pictures: page/dist/dev.html at 2000, 1440 and 390 px, light and dark, in a headless Chrome
// with its own temporary profile, muted, over the DevTools protocol. No packages. Viewport shots only
// (captureBeyondViewport resizes the page: Brain note chrome-headless-screenshot-traps).
//   python3 page/build.py && node page/dev/audit_shots.mjs page/dist/dev.html <out dir> <prefix> [scene,scene]
// Writes <prefix>-<scene>.png at full size; page/dev/shrink_shots.py makes them small.
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const [, , devHtml, outDir, prefix = "shot", only = ""] = process.argv;
const want = new Set(only.split(",").filter(Boolean));
const CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome";
const prof = fs.mkdtempSync(path.join(os.tmpdir(), "vd-chrome-"));
const chrome = spawn(CHROME, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${prof}`, "--mute-audio",
  "--no-first-run", "--no-default-browser-check", "--hide-scrollbars", "--force-color-profile=srgb", "about:blank"],
  { stdio: ["ignore", "ignore", "pipe"] });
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
let cur = "";
async function open(width, height, scheme, phone) {
  const key = [width, height, scheme, phone].join("|");
  await S("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: phone ? 2 : 1, mobile: !!phone });
  await S("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" },
    { name: "prefers-color-scheme", value: scheme }] });
  if (key === cur) return;
  cur = key;
  await S("Page.navigate", { url: "file://" + path.resolve(devHtml) });
  await sleep(500);
  await js(`localStorage.removeItem("vd-ui-v2"); localStorage.removeItem("vd-ui-v1");`);
  await S("Page.reload", {});
  await sleep(3200);
}
const settle = `window.__vd.DK.pointerAt = 0; window.__vd.DK.scrollAt = 0; window.__vd.DK.hoverId = 0;
  const t = document.getElementById("toast"); if (t) t.hidden = true;
  await new Promise((r) => setTimeout(r, 900));`;
const tab = (lane) => `location.hash = "${lane}"; await new Promise((r) => setTimeout(r, 900));`;
const seg = (bar, v) => `document.querySelector('#${bar} [data-v="${v}"]').click(); await new Promise((r) => setTimeout(r, 700));`;
// The bounding box of a card, for close-ups.
const box = (sel) => `const el = document.querySelector(${JSON.stringify(sel)}); if (!el) return null;
  el.scrollIntoView({ block: "center" }); await new Promise((r) => setTimeout(r, 500));
  const r = el.getBoundingClientRect(); return { x: Math.max(0, r.left + scrollX - 8), y: Math.max(0, r.top + scrollY - 8), width: r.width + 16, height: Math.min(r.height + 16, innerHeight) };`;

async function shot(name, clip) {
  await sleep(350);
  const params = { format: "png" };
  if (clip) params.clip = { ...clip, scale: 1 };
  const { data } = await S("Page.captureScreenshot", params);
  const file = path.join(outDir, `${prefix}-${name}.png`);
  fs.writeFileSync(file, Buffer.from(data, "base64"));
  console.log(path.basename(file), Math.round(fs.statSync(file).size / 1024) + " KB");
}
const facts = `const g = document.getElementById("grid"); const DK = window.__vd && window.__vd.DK;
  return { lane: window.__vd.S.lane, cols: DK && DK.cols && DK.cols.n, cards: DK && DK.ids.length,
    docW: document.documentElement.scrollWidth, vw: innerWidth,
    tally: (document.getElementById("tally") || {}).textContent };`;

// The cards the close-ups and the round-3 scenes show, read from the dev page and its fixtures, so a new capture
// needs no edit here: P and Q carry the desk's photo options (window.__mockPhotoIds), `badges` two different
// checks, `long` the tallest live card under Older whose photos are in the capture, `clip` the first clip with a poster,
// `relayed` a relayed quote and `bare` a card without photos (null when the capture holds none).
async function targets() {
  await open(1440, 900, "light", false);
  const t = await js(`const F = window.__FIX, done = ["posted", "skipped", "duplicate"], ids = window.__mockPhotoIds || [];
    const rows = Object.values(F.live ? F.live.lanes : {}).flatMap((f) => f.drafts);
    const thumbs = (id) => !!F.img[id + "-1-thumb"];
    const deck = () => [...document.querySelectorAll("#grid article")];
    const go = async (lane, show) => { location.hash = lane; await new Promise((r) => setTimeout(r, 900));
      if (show) { document.querySelector('#show [data-v="' + show + '"]').click(); await new Promise((r) => setTimeout(r, 700)); } };
    await go("news", "todo");
    const differ = (d) => d.photoInfo && d.photoInfo["1"] && d.photoInfo["2"] && d.photoInfo["1"].check !== d.photoInfo["2"].check;
    const badges = deck().map((a) => rows.find((d) => String(d.id) === a.dataset.id)).find((d) => d && differ(d) && thumbs(d.id));
    await go("news", "older");
    const tall = deck().filter((a) => thumbs(a.dataset.id) && rows.some((d) => String(d.id) === a.dataset.id))
      .sort((a, b) => b.getBoundingClientRect().height - a.getBoundingClientRect().height)[0];
    await go("news", "todo");
    await go("clips");
    const clip = deck().find((a) => thumbs(a.dataset.id));
    const relayed = rows.find((d) => d.viaAccount || d.via === "xquote");
    const bare = rows.find((d) => !d.hasImages && !d.hasVideo && !done.includes(d.column));
    return { P: ids[0] || 0, Q: ids[1] || 0, badges: badges ? badges.id : ids[0] || 0, long: tall ? Number(tall.dataset.id) : 0,
      clip: clip ? Number(clip.dataset.id) : 0, relayed: relayed ? { id: relayed.id, lane: window.VD.laneOf(relayed) } : null,
      bare: bare ? { id: bare.id, lane: window.VD.laneOf(bare) } : null };`);
  cur = "";       // the first scene loads the page afresh
  return t;
}
const card = (id) => (id ? `#grid article[data-id='${id}']` : null);
const panel = (id, then = "") => tab("news") + `const b = document.querySelector("#grid article[data-id='${id}'] .shot");
    if (!b || !document.getElementById("pp")) return "skip"; b.click(); await new Promise((r) => setTimeout(r, 1800));` + then;

// A scene: [name, width, height, scheme, phone, setup js, clip selector?]. A close-up whose card the capture
// does not hold (selector null) is skipped.
const scenes = (T) => [
  ["2000-dark-news", 2000, 1250, "dark", false, tab("news")],
  ["2000-light-news", 2000, 1250, "light", false, tab("news")],
  ["1440-dark-news", 1440, 900, "dark", false, tab("news")],
  ["1440-light-news", 1440, 900, "light", false, tab("news")],
  ["1440-dark-news-scrolled", 1440, 900, "dark", false, tab("news") + `window.scrollTo(0, 900);`],
  ["1440-dark-clips", 1440, 900, "dark", false, tab("clips")],
  ["1440-light-quotes", 1440, 900, "light", false, tab("quotes")],
  ["1440-dark-results", 1440, 900, "dark", false, tab("results")],
  ["390-dark-news", 390, 844, "dark", true, tab("news")],
  ["390-light-news", 390, 844, "light", true, tab("news")],
  ["390-light-news-scrolled", 390, 844, "light", true, tab("news") + `window.scrollTo(0, 700);`],
  ["390-dark-clips", 390, 844, "dark", true, tab("clips")],
  ["390-light-quotes", 390, 844, "light", true, tab("quotes")],
  // Close-ups at 1440: a held card, a long card, a clip card.
  ["1440-light-card-held", 1440, 900, "light", false, tab("news"), "#grid article[data-held='true']"],
  ["1440-light-card-long", 1440, 900, "light", false, tab("news") + seg("show", "older"), card(T.long)],
  ["1440-dark-card-clip", 1440, 900, "dark", false, tab("clips"), card(T.clip)],
  // Round 3: the Photos panel with the desk's own options, the check badges, a relayed quote, a card without photos.
  ["1440-light-panel", 1440, 900, "light", false, panel(T.P)],
  ["1440-dark-panel", 1440, 900, "dark", false, panel(T.Q)],
  ["390-light-panel", 390, 844, "light", true, panel(T.P)],
  ["390-dark-panel-options", 390, 844, "dark", true, panel(T.P, `
    const g = document.querySelector("#pp .ppgroups"); if (g) g.scrollIntoView({ block: "start" }); await new Promise((r) => setTimeout(r, 900));`)],
  ["1440-light-card-badges", 1440, 900, "light", false, tab("news"), card(T.badges)],
  ["1440-dark-card-relayed", 1440, 900, "dark", false, tab(T.relayed ? T.relayed.lane : "quotes"), card(T.relayed && T.relayed.id)],
  ["1440-light-card-placeholder", 1440, 900, "light", false, tab(T.bare ? T.bare.lane : "news"), card(T.bare && T.bare.id)],
];

fs.mkdirSync(outDir, { recursive: true });
const report = {};
try {
  const T = await targets();
  console.log("cards", JSON.stringify(T));
  for (const [name, w, h, scheme, phone, setup, clipSel] of scenes(T)) {
    if (want.size && !want.has(name)) continue;
    if (clipSel === null) { console.log(name, "skipped (the capture holds no card for it)"); continue; }
    await open(w, h, scheme, phone);
    await js(`window.scrollTo(0, 0); document.getElementById("pp") && !document.getElementById("pp").hidden && document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));`);
    const r = await js(setup + settle);
    if (r === "skip") { console.log(name, "skipped"); continue; }
    report[name] = await js(facts);
    let clip = null;
    if (clipSel) {
      clip = await js(box(clipSel));
      if (!clip) { console.log(name, "skipped (no", clipSel + ")"); continue; }
      await js(settle);
    }
    await shot(name, clip);
  }
} finally {
  console.log(JSON.stringify(report));
  if (errors.length) console.log("PAGE ERRORS", JSON.stringify(errors.slice(0, 10)));
  ws.close();
  chrome.kill("SIGTERM");
  await sleep(500);
  fs.rmSync(prof, { recursive: true, force: true });
}
