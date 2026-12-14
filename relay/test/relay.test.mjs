// node --test test/   (no packages: Node's own runner, Request/Response/Headers and WebCrypto)
import assert from "node:assert/strict";
import { afterEach, beforeEach, test } from "node:test";

import worker, { family, handle, MAX_BYTES, sameSecret, USER_AGENTS } from "../src/index.js";

const KEY = "k".repeat(24) + "-relay-test-secret-0123456789";
const ENV = { RELAY_KEY: KEY };
const FLICKR = "https://live.staticflickr.com/65535/55347806562_fdb61229e4_k.jpg";
const JPEG = new Uint8Array([0xff, 0xd8, 0xff, 0xe0, 1, 2, 3, 4, 5, 6, 7, 8]);

function req(target, { key = KEY, method = "GET", path = "/fetch", headers = {} } = {}) {
  const u = new URL(`https://val-desk-relay.example.workers.dev${path}`);
  if (target !== undefined) u.searchParams.set("url", target);
  const h = new Headers(headers);
  if (key !== null) h.set("x-relay-key", key);
  return new Request(u, { method, headers: h });
}

function upstream(status, body = JPEG, headers = { "content-type": "image/jpeg" }) {
  return new Response(body, { status, headers });
}

function recorder(...answers) {
  const calls = [];
  const fn = async (url, init) => {
    calls.push({ url, init });
    const next = answers.length > 1 ? answers.shift() : answers[0];
    if (next instanceof Error) throw next;
    return typeof next === "function" ? next(url, init) : next;
  };
  fn.calls = calls;
  return fn;
}

let logged;
const saved = {};
beforeEach(() => {
  logged = [];
  for (const k of ["log", "info", "warn", "error", "debug"]) {
    saved[k] = console[k];
    console[k] = (...a) => logged.push(a);
  }
});
afterEach(() => {
  for (const k of Object.keys(saved)) console[k] = saved[k];
  assert.deepEqual(logged, [], "the relay must never log anything");
});

test("only the four allowed hosts, https, no userinfo and no port", () => {
  assert.equal(family(FLICKR), "flickr");
  assert.equal(family("https://farm66.staticflickr.com/1/2_3_k.jpg"), "flickr");
  assert.equal(family("https://www.reddit.com/r/ValorantCompetitive/new.json"), "reddit");
  assert.equal(family("https://old.reddit.com/r/VALORANT/"), "reddit");
  assert.equal(family("https://liquipedia.net/valorant/api.php?action=query"), "liquipedia");
  for (const bad of [
    "http://live.staticflickr.com/a.jpg",
    "https://staticflickr.com/a.jpg",
    "https://live.staticflickr.com.evil.example/a.jpg",
    "https://evil.example/?u=live.staticflickr.com",
    "https://live.staticflickr.com@evil.example/a.jpg",
    "https://user:pw@live.staticflickr.com/a.jpg",
    "https://live.staticflickr.com:8443/a.jpg",
    "https://reddit.com/r/VALORANT",
    "https://evil.reddit.com/",
    "https://liquipedia.net.evil.example/",
    "https://api.liquipedia.net/api/v3/match",
    "https://93.184.216.34/",
    "ftp://liquipedia.net/",
    "not a url",
    "",
  ]) {
    assert.equal(family(bad), "", bad);
  }
});

test("the key is compared whole", async () => {
  assert.equal(await sameSecret(KEY, KEY), true);
  assert.equal(await sameSecret(KEY + "x", KEY), false);
  assert.equal(await sameSecret(KEY.slice(0, -1), KEY), false);
  assert.equal(await sameSecret("", KEY), false);
});

test("GET only", async () => {
  const f = recorder(upstream(200));
  for (const method of ["POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"]) {
    const r = await handle(req(FLICKR, { method }), ENV, f);
    assert.equal(r.status, 405, method);
    assert.equal(r.headers.get("allow"), "GET");
    assert.ok(r.headers.get("x-relay-error"));
  }
  assert.equal(f.calls.length, 0);
});

test("no key, a wrong key, or no secret configured: refused before anything is fetched", async () => {
  const f = recorder(upstream(200));
  assert.equal((await handle(req(FLICKR, { key: null }), ENV, f)).status, 401);
  assert.equal((await handle(req(FLICKR, { key: "nope" }), ENV, f)).status, 401);
  assert.equal((await handle(req(FLICKR, { key: KEY.toUpperCase() }), ENV, f)).status, 401);
  assert.equal((await handle(req(FLICKR), {}, f)).status, 503);
  assert.equal((await handle(req(FLICKR), { RELAY_KEY: "short" }, f)).status, 503);
  // an unknown path says nothing until the key is right
  assert.equal((await handle(req(FLICKR, { key: null, path: "/" }), ENV, f)).status, 401);
  assert.equal(f.calls.length, 0);
});

test("bad requests: unknown path, no url, two urls, a refused host", async () => {
  const f = recorder(upstream(200));
  assert.equal((await handle(req(FLICKR, { path: "/" }), ENV, f)).status, 404);
  assert.equal((await handle(req(FLICKR, { path: "/fetch/x" }), ENV, f)).status, 404);
  assert.equal((await handle(req(undefined), ENV, f)).status, 400);
  const two = new URL("https://r.example/fetch");
  two.searchParams.append("url", FLICKR);
  two.searchParams.append("url", "https://evil.example/");
  assert.equal((await handle(new Request(two, { headers: { "x-relay-key": KEY } }), ENV, f)).status, 400);
  const r = await handle(req("https://evil.example/a.jpg"), ENV, f);
  assert.equal(r.status, 403);
  assert.equal(r.headers.get("x-relay-error"), "that host is not on the relay's list");
  assert.equal((await handle(req("https://liquipedia.net/" + "a".repeat(2100)), ENV, f)).status, 414);
  assert.equal(f.calls.length, 0);
});

test("a Flickr photo comes back with its status, bytes and type; the key never goes upstream", async () => {
  const f = recorder(upstream(200, JPEG, { "content-type": "image/jpeg", "set-cookie": "a=b", "x-cache": "hit" }));
  const r = await handle(req(FLICKR + "#frag", { headers: { "user-agent": "python-requests", cookie: "c=d",
    accept: "image/*" } }), ENV, f);
  assert.equal(r.status, 200);
  assert.equal(r.headers.get("content-type"), "image/jpeg");
  assert.equal(r.headers.get("x-relay-upstream"), "200");
  assert.equal(r.headers.get("set-cookie"), null);
  assert.deepEqual(new Uint8Array(await r.arrayBuffer()), JPEG);
  assert.equal(f.calls.length, 1);
  const { url, init } = f.calls[0];
  assert.equal(url, FLICKR);
  assert.equal(init.method, "GET");
  assert.equal(init.redirect, "manual");
  assert.equal(init.headers.get("user-agent"), USER_AGENTS.flickr);
  assert.equal(init.headers.get("accept"), "image/*");
  assert.equal(init.headers.get("x-relay-key"), null);
  assert.equal(init.headers.get("cookie"), null);
  assert.deepEqual([...init.headers.keys()].sort(), ["accept", "user-agent"]);
});

test("Liquipedia gets its own User-Agent and gzip; Reddit a descriptive one", async () => {
  const f = recorder(() => upstream(200, "{}", { "content-type": "application/json" }));
  await handle(req("https://liquipedia.net/valorant/api.php?action=query&format=json"), ENV, f);
  assert.equal(f.calls[0].init.headers.get("user-agent"), "val-desk/1.0 (VALORANT news desk photo lookup)");
  assert.equal(f.calls[0].init.headers.get("accept-encoding"), "gzip");
  await handle(req("https://www.reddit.com/r/ValorantCompetitive/new.json?limit=5"), ENV, f);
  assert.match(f.calls[1].init.headers.get("user-agent"), /val-desk/);
  assert.equal(f.calls[1].init.headers.get("accept-encoding"), null);
});

test("upstream refusals pass through as they are", async () => {
  for (const status of [403, 404, 410, 429, 500]) {
    const f = recorder(upstream(status, "no", { "content-type": "text/plain", "retry-after": "60" }));
    const r = await handle(req(FLICKR), ENV, f);
    assert.equal(r.status, status);
    assert.equal(r.headers.get("x-relay-upstream"), String(status));
    assert.equal(r.headers.get("x-relay-error"), null);
    assert.equal(r.headers.get("retry-after"), "60");
    assert.equal(await r.text(), "no");
  }
});

test("a redirect to an allowed host is followed; anywhere else it comes back unfollowed", async () => {
  const moved = new Response(null, { status: 302, headers: { location: "https://farm66.staticflickr.com/x_k.jpg" } });
  const f = recorder(moved, upstream(200));
  const r = await handle(req(FLICKR), ENV, f);
  assert.equal(r.status, 200);
  assert.equal(f.calls.length, 2);
  assert.equal(f.calls[1].url, "https://farm66.staticflickr.com/x_k.jpg");
  assert.equal(r.headers.get("x-relay-final-url"), "https://farm66.staticflickr.com/x_k.jpg");

  const away = new Response(null, { status: 302, headers: { location: "https://s.yimg.com/photo_unavailable.png" } });
  const g = recorder(away);
  const r2 = await handle(req(FLICKR), ENV, g);
  assert.equal(r2.status, 302);
  assert.equal(r2.headers.get("x-relay-redirect"), "https://s.yimg.com/photo_unavailable.png");
  assert.equal(g.calls.length, 1);

  const relative = new Response(null, { status: 301, headers: { location: "/valorant/Main_Page" } });
  const h = recorder(relative, upstream(200, "ok", { "content-type": "text/html" }));
  await handle(req("https://liquipedia.net/valorant/"), ENV, h);
  assert.equal(h.calls[1].url, "https://liquipedia.net/valorant/Main_Page");

  const loop = () => new Response(null, { status: 302, headers: { location: FLICKR } });
  const k = recorder(loop);
  const r3 = await handle(req(FLICKR), ENV, k);
  assert.equal(r3.status, 508);
  assert.equal(k.calls.length, 4);
});

test("a body over 15 MB is refused, by its declared length or as it streams", async () => {
  const declared = new Response("x", { status: 200, headers: { "content-length": String(MAX_BYTES + 1) } });
  const r = await handle(req(FLICKR), ENV, recorder(declared));
  assert.equal(r.status, 413);
  assert.ok(r.headers.get("x-relay-error"));

  const chunk = new Uint8Array(1024 * 1024);
  let sent = 0;
  const stream = new ReadableStream({
    pull(controller) {
      if (sent > MAX_BYTES) return controller.close();
      sent += chunk.byteLength;
      controller.enqueue(chunk);
    },
  });
  const r2 = await handle(req(FLICKR), ENV, recorder(new Response(stream, { status: 200 })));
  assert.equal(r2.status, 413);
  assert.ok(sent <= MAX_BYTES + 2 * chunk.byteLength, "reading stops at the cap");

  const exactly = new Uint8Array(MAX_BYTES);
  const r3 = await handle(req(FLICKR), ENV, recorder(new Response(exactly, { status: 200 })));
  assert.equal(r3.status, 200);
  assert.equal((await r3.arrayBuffer()).byteLength, MAX_BYTES);
});

test("a failed or slow upstream is the relay's 502 or 504, with no detail of the target", async () => {
  const r = await handle(req(FLICKR), ENV, recorder(new TypeError("connect ECONNREFUSED 1.2.3.4")));
  assert.equal(r.status, 502);
  assert.doesNotMatch(await r.text(), /1\.2\.3\.4|staticflickr/);
  const slow = Object.assign(new Error("t"), { name: "TimeoutError" });
  assert.equal((await handle(req(FLICKR), ENV, recorder(slow))).status, 504);
});

test("statuses without a body are answered without one", async () => {
  const r = await handle(req(FLICKR), ENV, recorder(new Response(null, { status: 304 })));
  assert.equal(r.status, 304);
  assert.equal(r.body, null);
});

test("the module's default export never throws", async () => {
  const r = await worker.fetch(new Request("https://r.example/fetch?url=x", { method: "GET" }), ENV);
  assert.equal(r.status, 401);
});
