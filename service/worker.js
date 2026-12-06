// Fubuki device-report service (Cloudflare Worker + KV).
// POST /v1/report  {"app":"2.9.0","ids":["VEN_8086&DEV_15F3", ...],"boards":["MSI|MAG B650 TOMAHAWK WIFI"],"oem":["Dell|0B0F|11"]}
//   - from opted-in copies of the app: hardware-ID search terms, the motherboard model, and (Dell/HP/Lenovo PCs) the model ID.
//   Stores each new hardware-ID query once. Nothing else is kept: no IP address, no PC name, no account, no counts per user.
// GET  /v1/ids  (Authorization: Bearer <FEED_KEY>)  - the daily Catalog job reads the list of IDs to look up.
const ID = /^[A-Z0-9_&]{6,90}$/;
const MAX_IDS = 300;
const BOARD = /^(ASUS|MSI|Gigabyte|ASRock)\|[A-Za-z0-9 \-()\/.+]{3,60}$/;
const OEM = /^(Dell\|[0-9A-F]{4}\|(10|11)|HP\|[0-9A-F]{4}\|(10|11)\|[0-9A-Z]{4}|Lenovo\|[0-9A-Z]{4}\|(10|11))$/;

async function addAll(env, prefix, values) {
  let added = 0;
  for (const v of values) {
    if (await env.IDS.get(prefix + v) === null) { await env.IDS.put(prefix + v, new Date().toISOString().slice(0, 10)); added++; }
  }
  return added;
}

async function listAll(env, prefix) {
  const out = []; let cursor;
  do {
    const page = await env.IDS.list({ prefix, cursor });
    out.push(...page.keys.map(k => k.name.slice(prefix.length)));
    cursor = page.list_complete ? undefined : page.cursor;
  } while (cursor);
  return out;
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    if (req.method === "POST" && url.pathname === "/v1/report") {
      let body;
      try { body = await req.json(); } catch { return new Response("bad json", { status: 400 }); }
      const ids = [...new Set((Array.isArray(body?.ids) ? body.ids : []).map(x => String(x).toUpperCase()))]
        .filter(x => ID.test(x) && /(VEN|VID)_[0-9A-F]{4}|^[A-Z]{3}[0-9A-F]{4}$/.test(x))
        .slice(0, MAX_IDS);
      const boards = [...new Set((Array.isArray(body?.boards) ? body.boards : []).map(String))].filter(x => BOARD.test(x)).slice(0, 2);
      const oem = [...new Set((Array.isArray(body?.oem) ? body.oem : []).map(x => String(x).toUpperCase().replace(/^DELL/, "Dell").replace(/^LENOVO/, "Lenovo")))].filter(x => OEM.test(x)).slice(0, 2);
      const added = await addAll(env, "id:", ids) + await addAll(env, "board:", boards) + await addAll(env, "oem:", oem);
      return Response.json({ ok: true, received: ids.length + boards.length + oem.length, added });
    }
    if (req.method === "GET" && url.pathname === "/v1/ids") {
      if (!env.FEED_KEY || env.FEED_KEY.length < 16 || req.headers.get("Authorization") !== "Bearer " + env.FEED_KEY) return new Response("forbidden", { status: 403 });
      return Response.json({ ids: await listAll(env, "id:"), boards: await listAll(env, "board:"), oem: await listAll(env, "oem:") });
    }
    return new Response("Fubuki device-report service", { status: 404 });
  },
};
