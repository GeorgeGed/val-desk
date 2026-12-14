// val-desk-relay: one keyed GET hop from Cloudflare to a short list of hosts (ROUND2 contract 4).
//
// Why: Flickr's image CDN (live.staticflickr.com) answers 403 to every Google Cloud address, so the
// VAL Desk engine on Cloud Run could only store photo URLs and George's Mac had to download every
// photo. Liquipedia also refuses Cloud Run (429), and the sources lane needs Reddit. A request that
// leaves from Cloudflare instead is served.
//
//   GET <relay>/fetch?url=<urlencoded https URL>      header  x-relay-key: <secret>
//
// It answers with the upstream status, body and content type. The relay's own refusals carry an
// `x-relay-error` header so a caller can tell them from the upstream's; a proxied answer carries
// `x-relay-upstream: <status>`.
//
// Rules (not an open proxy):
//   - the secret header is required (compared in constant time against the RELAY_KEY Worker secret;
//     with no secret configured every request is refused);
//   - GET only;
//   - https only, no user:password@, no port, and only these hosts: *.staticflickr.com,
//     www.reddit.com, old.reddit.com, liquipedia.net. A redirect is followed only to an allowed host,
//     at most 3 times; any other redirect comes back to the caller unfollowed;
//   - the caller's headers are never forwarded (only Accept); the relay sets the User-Agent per host;
//   - bodies over 15 MB are refused;
//   - nothing is logged: no console output at all, and observability is off in wrangler.jsonc, so no
//     query string, target URL or secret is ever written anywhere.

export const MAX_BYTES = 15 * 1024 * 1024;
export const MAX_REDIRECTS = 3;
export const MAX_URL_LENGTH = 2048;
export const TIMEOUT_MS = 25000;
const MIN_KEY_LENGTH = 32;

export const USER_AGENTS = {
  flickr: "val-desk-relay/1.0 (VALORANT news desk photo relay)",
  reddit: "web:val-desk:1.0 (VALORANT news desk; read-only, low volume)",
  liquipedia: "val-desk/1.0 (VALORANT news desk photo lookup)",
};

// The response headers passed back besides the status and the body.
const PASS_HEADERS = ["content-type", "last-modified", "etag", "retry-after", "cache-control"];
const NULL_BODY = new Set([101, 204, 205, 304]);
const REDIRECTS = new Set([301, 302, 303, 307, 308]);

/** Which allowed family a URL belongs to ("flickr" | "reddit" | "liquipedia"), or "" when it is refused. */
export function family(raw) {
  let u;
  try {
    u = new URL(raw);
  } catch {
    return "";
  }
  if (u.protocol !== "https:" || u.username || u.password || u.port) return "";
  const host = u.hostname.toLowerCase();
  if (host.endsWith(".staticflickr.com") && host.length > ".staticflickr.com".length) {
    const label = host.slice(0, -".staticflickr.com".length);
    if (/^[a-z0-9-]+(\.[a-z0-9-]+)*$/.test(label)) return "flickr";
    return "";
  }
  if (host === "www.reddit.com" || host === "old.reddit.com") return "reddit";
  if (host === "liquipedia.net") return "liquipedia";
  return "";
}

function refuse(status, error, extra = {}) {
  return new Response(JSON.stringify({ error }), {
    status,
    headers: { "content-type": "application/json", "x-relay-error": error, "cache-control": "no-store", ...extra },
  });
}

async function sha256(text) {
  const data = new TextEncoder().encode(String(text));
  return new Uint8Array(await crypto.subtle.digest("SHA-256", data));
}

/** Constant-time comparison of two strings (their SHA-256 digests, so the lengths always match). */
export async function sameSecret(given, expected) {
  if (!given || !expected) return false;
  const [a, b] = await Promise.all([sha256(given), sha256(expected)]);
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a[i] ^ b[i];
  return diff === 0;
}

function upstreamHeaders(fam, request) {
  const headers = new Headers({ "user-agent": USER_AGENTS[fam] });
  const accept = request.headers.get("accept");
  if (accept && accept.length <= 200) headers.set("accept", accept);
  if (fam === "liquipedia") headers.set("accept-encoding", "gzip");
  return headers;
}

/** The body, read whole while it stays under MAX_BYTES; null when it grew past the cap. */
async function readCapped(response) {
  const declared = Number(response.headers.get("content-length") || "0");
  if (declared > MAX_BYTES) {
    try {
      await response.body?.cancel();
    } catch {
      // nothing to do: the answer is refused either way
    }
    return null;
  }
  if (!response.body) return new Uint8Array(0);
  const reader = response.body.getReader();
  const chunks = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > MAX_BYTES) {
      try {
        await reader.cancel();
      } catch {
        // as above
      }
      return null;
    }
    chunks.push(value);
  }
  const out = new Uint8Array(total);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.byteLength;
  }
  return out;
}

async function relay(request, target, fetcher) {
  let url = target;
  let fam = family(url);
  let hops = 0;
  for (;;) {
    let upstream;
    try {
      upstream = await fetcher(url, {
        method: "GET",
        headers: upstreamHeaders(fam, request),
        redirect: "manual",
        signal: AbortSignal.timeout(TIMEOUT_MS),
        ...(fam === "flickr"
          ? { cf: { cacheEverything: true, cacheTtlByStatus: { "200-299": 86400, "300-599": 0 } } }
          : {}),
      });
    } catch (err) {
      const name = err && err.name === "TimeoutError" ? "the upstream took too long" : "the upstream fetch failed";
      return refuse(name === "the upstream took too long" ? 504 : 502, name);
    }
    if (REDIRECTS.has(upstream.status) && upstream.headers.get("location")) {
      let next;
      try {
        next = new URL(upstream.headers.get("location"), url).toString();
      } catch {
        next = "";
      }
      try {
        await upstream.body?.cancel();
      } catch {
        // the redirect's own body is never used
      }
      if (next && family(next) && hops < MAX_REDIRECTS) {
        hops += 1;
        url = next;
        fam = family(next);
        continue;
      }
      if (next && family(next)) return refuse(508, "too many redirects");
      // Not followed: the caller sees where it pointed (Flickr's photo-unavailable placeholder, a login page).
      return new Response(null, {
        status: upstream.status,
        headers: { "x-relay-upstream": String(upstream.status), "x-relay-redirect": next.slice(0, 500),
          "cache-control": "no-store" },
      });
    }
    const body = await readCapped(upstream);
    if (body === null) return refuse(413, "the upstream body is over 15 MB");
    const headers = new Headers({ "x-relay-upstream": String(upstream.status) });
    for (const name of PASS_HEADERS) {
      const v = upstream.headers.get(name);
      if (v) headers.set(name, v);
    }
    if (hops) headers.set("x-relay-final-url", url.slice(0, 500));
    return new Response(NULL_BODY.has(upstream.status) ? null : body, { status: upstream.status, headers });
  }
}

export async function handle(request, env, fetcher = (u, i) => fetch(u, i)) {
  if (request.method !== "GET") return refuse(405, "GET only", { allow: "GET" });
  const expected = env && typeof env.RELAY_KEY === "string" ? env.RELAY_KEY : "";
  if (expected.length < MIN_KEY_LENGTH) return refuse(503, "the relay has no key configured");
  if (!(await sameSecret(request.headers.get("x-relay-key") || "", expected))) {
    return refuse(401, "wrong or missing x-relay-key");
  }
  const u = new URL(request.url);
  if (u.pathname !== "/fetch") return refuse(404, "unknown path: use /fetch?url=");
  const targets = u.searchParams.getAll("url");
  if (targets.length !== 1 || !targets[0]) return refuse(400, "send exactly one url parameter");
  const target = targets[0];
  if (target.length > MAX_URL_LENGTH) return refuse(414, "the url is too long");
  if (!family(target)) return refuse(403, "that host is not on the relay's list");
  let clean;
  try {
    const t = new URL(target);
    t.hash = "";
    clean = t.toString();
  } catch {
    return refuse(400, "not a URL");
  }
  return relay(request, clean, fetcher);
}

export default {
  async fetch(request, env) {
    try {
      return await handle(request, env);
    } catch {
      return refuse(500, "the relay failed");
    }
  },
};
