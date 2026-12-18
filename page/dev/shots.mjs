// Full-size screenshots of page/dist/dev.html at 2000, 1440 and 390 px, in a headless Chrome with its own
// temporary profile, muted, over the DevTools protocol. No packages.
//   python3 page/build.py && node page/dev/shots.mjs page/dist/dev.html docs/lanes/page2-shots
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const [, , devHtml, outDir] = process.argv;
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
ws.addEventListener("message", (e) => {
  const msg = JSON.parse(e.data);
  if (msg.id && pending.has(msg.id)) { const { resolve, reject } = pending.get(msg.id); pending.delete(msg.id); msg.error ? reject(new Error(JSON.stringify(msg.error))) : resolve(msg.result); }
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
async function open(width, height, phone, scheme) {
  await S("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: phone ? 2 : 1, mobile: !!phone });
  await S("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "no-preference" },
    { name: "prefers-color-scheme", value: scheme || "dark" }] });
  await S("Page.navigate", { url: "file://" + path.resolve(devHtml) });
  await sleep(600);
  await js(`localStorage.removeItem("vd-ui-v2"); localStorage.removeItem("vd-ui-v1");`);
  await S("Page.reload", {});
  await sleep(3500);
}
async function shot(name) {
  await sleep(400);
  const { data } = await S("Page.captureScreenshot", { format: "jpeg", quality: 70 });
  const file = path.join(outDir, name);
  fs.writeFileSync(file, Buffer.from(data, "base64"));
  console.log(name, Math.round(fs.statSync(file).size / 1024) + " KB");
}
const tab = (lane) => `[...document.querySelectorAll("#lanenav button, #lanetabs button")].find((b) => (b.dataset.lane || b.textContent).toLowerCase().includes("${lane}")).click(); await new Promise((r) => setTimeout(r, 900));`;
const seg = (bar, v) => `document.querySelector('#${bar} [data-v="${v}"]').click(); await new Promise((r) => setTimeout(r, 700));`;
const stats = `const g = document.getElementById("grid"); const DK = window.__vd && window.__vd.DK;
  return { lane: window.__vd.S.lane, cols: DK && DK.cols, width: g && g.clientWidth, cards: DK && DK.ids.length,
    tally: document.getElementById("tally").textContent };`;

fs.mkdirSync(outDir, { recursive: true });
const report = {};
try {
  // ── 2000 px ──
  await open(2000, 1250);
  report["2000 news medium"] = await js(stats);
  await shot("01-2000-news-medium.jpg");
  await js(`window.__vd.DK.pointerAt = 0; window.__mockArrive(); await new Promise((r) => setTimeout(r, 1500));`);
  report["2000 news after arrival"] = await js(stats);
  await shot("02-2000-news-new-arrival.jpg");
  await js(tab("clips"));
  report["2000 clips most viewed"] = await js(stats);
  await shot("03-2000-clips-most-viewed.jpg");
  await js(seg("size", "narrow"));
  report["2000 clips narrow"] = await js(stats);
  await shot("04-2000-clips-narrow.jpg");
  await js(seg("size", "one") + tab("news"));
  report["2000 news one"] = await js(stats);
  await shot("05-2000-news-one.jpg");
  await open(2000, 1250, false, "light");
  report["2000 news light"] = await js(stats);
  await shot("06-2000-news-light.jpg");

  // ── 1440 px ──
  await open(1440, 900);
  report["1440 news medium"] = await js(stats);
  await shot("07-1440-news-medium.jpg");
  await js(seg("show", "older"));
  report["1440 news older"] = await js(stats);
  await shot("08-1440-news-older.jpg");
  await js(seg("show", "todo") + tab("clips") + seg("sort", "event"));
  report["1440 clips latest"] = await js(stats);
  await shot("09-1440-clips-latest.jpg");
  // George works on a card: the one he marks posted stays in place, faded, and a post that arrives
  // meanwhile waits behind the "1 new post" button.
  await js(tab("news") + `
    const deck = document.getElementById("deck");
    const art = deck.querySelector("article[data-id]");      // the first card on the deck
    const btn = art.querySelector('[data-act="posted"]');
    btn.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, pointerType: "mouse" }));
    btn.click();
    await new Promise((r) => setTimeout(r, 400));
    window.__mockArrive();
    for (let i = 0; i < 4; i++) { btn.dispatchEvent(new PointerEvent("pointermove", { bubbles: true, pointerType: "mouse" })); await new Promise((r) => setTimeout(r, 300)); }
    document.getElementById("toast") && (document.getElementById("toast").hidden = true);`);
  report["1440 held after posted"] = await js(`const DK = window.__vd.DK; return { held: DK.held, waiting: DK.waiting, ids: DK.ids, pill: document.getElementById("newpill").textContent, leaving: [...document.querySelectorAll("#grid article[data-leaving]")].map((a) => a.dataset.id + ": " + a.dataset.leaving) };`);
  await shot("10-1440-held-while-working.jpg");
  await js(`window.__vd.DK.overControl = false; window.__vd.DK.pointerAt = 0; window.__vd.DK.acted.clear(); window.__vd.DK.copied = { id: 0, at: 0 }; await new Promise((r) => setTimeout(r, 2200));`);
  report["1440 settled"] = await js(`const DK = window.__vd.DK; return { held: DK.held, ids: DK.ids };`);
  await open(1440, 900);
  await js(`window.scrollTo(0, 1100); await new Promise((r) => setTimeout(r, 200)); window.__vd.DK.scrollAt = 0; window.__mockArrive(); await new Promise((r) => setTimeout(r, 1500));`);
  report["1440 scrolled, waiting"] = await js(`return { pill: document.getElementById("newpill").textContent, hidden: document.getElementById("newpill").hidden };`);
  await shot("11-1440-new-posts-button.jpg");

  // ── 390 px ──
  await open(390, 844, true);
  report["390 news"] = await js(stats);
  await shot("12-390-news.jpg");
  await js(tab("clips"));
  report["390 clips"] = await js(stats);
  await shot("13-390-clips.jpg");
  await js(tab("news") + seg("show", "older"));
  report["390 older"] = await js(stats);
  await shot("14-390-news-older.jpg");
} finally {
  console.log(JSON.stringify(report, null, 1));
  ws.close();
  chrome.kill("SIGTERM");
  await sleep(500);
  fs.rmSync(prof, { recursive: true, force: true });
}
