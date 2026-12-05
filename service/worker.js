// Fubuki device-report service (Cloudflare Worker + KV).
// POST /v1/report  {"app":"2.7.0","ids":["VEN_8086&DEV_15F3", ...]}  - from opted-in copies of the app.
//   Stores each new hardware-ID query once. Nothing else is kept: no IP address, no PC name, no account, no counts per user.
// GET  /v1/ids  (Authorization: Bearer <FEED_KEY>)  - the daily Catalog job reads the list of IDs to look up.
const ID = /^[A-Z0-9_&]{6,90}$/;
const MAX_IDS = 300;

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "POST" && url.pathname === "/v1/report") {
      let body;
      try { body = await req.json(); } catch { return new Response("bad json", { status: 400 }); }
      const ids = [...new Set((Array.isArray(body?.ids) ? body.ids : []).map(x => String(x).toUpperCase()))]
        .filter(x => ID.test(x) && /(VEN|VID)_[0-9A-F]{4}|^[A-Z]{3}[0-9A-F]{4}$/.test(x))
        .slice(0, MAX_IDS);
      let added = 0;
      for (const id of ids) {
        if (await env.IDS.get("id:" + id) === null) {
          await env.IDS.put("id:" + id, new Date().toISOString().slice(0, 10));
          added++;
        }
      }
      return Response.json({ ok: true, received: ids.length, added });
    }
    if (req.method === "GET" && url.pathname === "/v1/ids") {
      if (req.headers.get("Authorization") !== "Bearer " + env.FEED_KEY) return new Response("forbidden", { status: 403 });
      const out = [];
      let cursor;
      do {
        const page = await env.IDS.list({ prefix: "id:", cursor });
        out.push(...page.keys.map(k => k.name.slice(3)));
        cursor = page.list_complete ? undefined : page.cursor;
      } while (cursor);
      return Response.json({ ids: out });
    }
    return new Response("Fubuki device-report service", { status: 404 });
  },
};
