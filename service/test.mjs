// Tests for the device-report service:  node --test service/test.mjs   (in-memory stand-in for Cloudflare KV)
import { test } from "node:test";
import assert from "node:assert/strict";
import worker from "./worker.js";

function makeEnv(extra = {}) {
  const store = new Map();
  return { FEED_KEY: "feed_key_0123456789abcdef", ...extra, IDS: {
    get: async k => store.get(k) ?? null, put: async (k, v) => store.set(k, v),
    list: async ({ prefix }) => ({ keys: [...store.keys()].filter(k => k.startsWith(prefix)).map(name => ({ name })), list_complete: true }) } };
}
const report = (env, body) => worker.fetch(new Request("https://x/v1/report", { method: "POST", body: JSON.stringify(body) }), env);
const ids = (env, auth) => worker.fetch(new Request("https://x/v1/ids", { headers: auth ? { Authorization: auth } : {} }), env);

test("keeps valid IDs, boards and PC models, and drops anything else", async () => {
  const env = makeEnv();
  const r = await (await report(env, { ids: ["VEN_8086&DEV_15F3", "<script>", "x"], boards: ["MSI|MAG B650 TOMAHAWK WIFI", "Evil|thing"],
    oem: ["Acer|1234|11", "dell|0b0f|11", "Lenovo|21HM|11"] })).json();
  assert.equal(r.received, 4);
  const list = await (await ids(env, "Bearer feed_key_0123456789abcdef")).json();
  assert.deepEqual(list.ids, ["VEN_8086&DEV_15F3"]);
  assert.deepEqual(list.boards, ["MSI|MAG B650 TOMAHAWK WIFI"]);
  assert.deepEqual(list.oem.sort(), ["Dell|0B0F|11", "Lenovo|21HM|11"]);
});

test("the ID list needs the feed key, and is closed until one is set", async () => {
  assert.equal((await ids(makeEnv())).status, 403);
  assert.equal((await ids(makeEnv(), "Bearer wrong")).status, 403);
  assert.equal((await ids(makeEnv({ FEED_KEY: undefined }), "Bearer undefined")).status, 403);
});

test("bad JSON is refused", async () => {
  const r = await worker.fetch(new Request("https://x/v1/report", { method: "POST", body: "{" }), makeEnv());
  assert.equal(r.status, 400);
});
