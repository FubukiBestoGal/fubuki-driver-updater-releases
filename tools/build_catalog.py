#!/usr/bin/env python3
"""Daily Microsoft Update Catalog lookups for the driver feed.

Looks up each hardware-ID query once a day (instead of every customer's PC searching the Catalog itself) and writes
the results into catalog/<VENDOR>.json shards, e.g. catalog/VEN_8086.json. The app downloads only the shards for the
chip makers in its PC. Only search results are stored (update IDs, titles, versions, dates) - no driver files.

Queries come from catalog_ids.txt plus, when FUBUKI_REPORTS_URL / FUBUKI_REPORTS_KEY are set, the hardware IDs that
opted-in copies of the app have reported. At most MAX_SEARCHES a day, oldest-checked first, one request per second.
"""
import datetime as dt
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request

UA = "FubukiDriverFeed/1.0 (+https://github.com/FubukiBestoGal/fubuki-driver-updater-releases)"
SEARCH = "https://www.catalog.update.microsoft.com/Search.aspx?q="
MAX_SEARCHES = int(os.environ.get("MAX_SEARCHES", "1500"))
REFRESH_H = 22
RULES = 2           # raise when what we keep changes, so everything is looked up again at once
PAUSE = 1.0
KEEP_VERSIONS = 3   # per Windows release
KEEP_COPIES = 3     # of one version, per Windows release
QUERY_RE = re.compile(r"^[A-Z0-9_&]{6,90}$")

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

def iso(t):
    return t.isoformat().replace("+00:00", "Z")

def shard(q):
    m = re.search(r"\b(VEN|VID)_([0-9A-F]{4})", q)
    return f"{m.group(1)}_{m.group(2)}" if m else "OTHER"

def get(url, headers=None, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()

def parse(page):
    rows = []
    ids = list(dict.fromkeys(re.findall(r'<tr id="([0-9a-fA-F\-]{36})_R\d+"', page)))
    for uid in ids:
        def cell(n):
            m = re.search(rf'id="{uid}_C{n}_R\d+"[^>]*>(.*?)</td>', page, re.S)
            return clean(m.group(1)) if m else ""
        rows.append({"id": uid, "t": cell(1), "p": cell(2), "c": cell(3), "d": cell(4), "v": cell(5)})
    return rows

def vkey(v):
    return [int(x) for x in re.findall(r"\d+", v)]

def release(r):
    """The Windows release an entry is for ("26H1", "24H2", "Vibranium", ...): each needs its own newest drivers."""
    m = re.search(r"Windows (10|11)[^,]*,? (?:version )?(\d\dH\d|\d{4}|Vibranium)?", r["p"])
    return (m.group(1), m.group(2) or "") if m else ("", "")

def useful(rows):
    """Newest first, keeping room for every Windows release: the newest entries are often for a release most PCs don't run."""
    keep = {r["id"]: r for r in rows if "Driver" in r["c"] and ("Windows 11" in r["p"] or "Windows 10" in r["p"])}
    ordered = sorted(keep.values(), key=lambda r: vkey(r["v"]), reverse=True)
    out, versions, copies = [], {}, {}
    for r in ordered:
        rel = release(r)
        seen = versions.setdefault(rel, [])
        if r["v"] not in seen:
            if len(seen) >= KEEP_VERSIONS: continue
            seen.append(r["v"])
        n = copies.get((rel, r["v"]), 0)
        if n >= KEEP_COPIES: continue      # same version, listed per processor type; the app tries the next if one doesn't fit
        copies[(rel, r["v"])] = n + 1
        out.append(r)
    return out

def search(q):
    rows = parse(get(SEARCH + urllib.parse.quote(q)))
    # The first page holds 25 results, mostly Windows 11. Windows 10's have to be asked for by its release name.
    if rows and len(rows) >= 25 and not any("Windows 10" in r["p"] for r in rows):
        time.sleep(PAUSE)
        rows += parse(get(SEARCH + urllib.parse.quote(q + " Vibranium")))
    return rows

def load_queries(root):
    qs = set()
    path = os.path.join(root, "catalog_ids.txt")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            q = line.split("#", 1)[0].strip().upper()
            if QUERY_RE.match(q): qs.add(q)
    seeded = len(qs)
    url, key = os.environ.get("FUBUKI_REPORTS_URL", ""), os.environ.get("FUBUKI_REPORTS_KEY", "")
    if url and key:
        try:
            data = json.loads(get(url.rstrip("/") + "/v1/ids", {"Authorization": "Bearer " + key}))
            for q in data.get("ids", []):
                q = str(q).upper()
                if QUERY_RE.match(q): qs.add(q)
            print(f"Reported IDs: {len(qs) - seeded} new beyond the {seeded} seeded")
        except Exception as e:
            print(f"Reported IDs unavailable ({e}) - using the seed list only")
    return qs

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out = os.path.join(root, "catalog")
    os.makedirs(out, exist_ok=True)
    index_path = os.path.join(out, "_index.json")
    index = json.load(open(index_path)) if os.path.exists(index_path) else {"checked": {}}
    if index.get("rules") != RULES:
        index["checked"], index["rules"] = {}, RULES
    shards = {}
    def load_shard(name):
        if name not in shards:
            p = os.path.join(out, name + ".json")
            shards[name] = json.load(open(p)) if os.path.exists(p) else {"queries": {}}
        return shards[name]

    queries = load_queries(root)
    t = now()
    def age_h(q):
        c = index["checked"].get(q)
        return 1e9 if not c else (t - dt.datetime.fromisoformat(c.replace("Z", "+00:00"))).total_seconds() / 3600
    due = sorted((q for q in queries if age_h(q) >= REFRESH_H), key=age_h, reverse=True)[:MAX_SEARCHES]
    print(f"Catalog: {len(queries)} queries known, {len(due)} due today")

    done = fails = 0
    for q in due:
        try:
            rows = useful(search(q))
            s = load_shard(shard(q))
            s["queries"][q] = rows  # [] means "checked, nothing usable" - the app then doesn't search itself
            index["checked"][q] = iso(now())
            done += 1
        except Exception as e:
            fails += 1
            print(f"  {q}: failed ({e})")
            if fails >= 25 and done == 0:
                print("Catalog isn't answering - stopping for today"); break
        time.sleep(PAUSE)

    for name, s in shards.items():
        s["generated"] = iso(now())
        with open(os.path.join(out, name + ".json"), "w", encoding="utf-8") as f:
            json.dump(s, f, separators=(",", ":"), ensure_ascii=False, sort_keys=True)
    index["generated"] = iso(now())
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump(index, f, indent=0, sort_keys=True)
    print(f"Catalog: {done} searched, {fails} failed, {len(shards)} shards written")

if __name__ == "__main__":
    main()
