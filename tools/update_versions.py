#!/usr/bin/env python3
"""Daily: refresh latestVersion for knowledge.json entries that have a versionCheck.

versionCheck = {"urls": [...], "regex": "...one capture group with the version..."}
The highest version found on the first page that answers wins. A version is only ever raised,
never lowered, so a page redesign or a bad parse can't make Fubuki claim users are out of date.
"""
import json, re, sys, urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

def ver(v): return tuple(int(x) for x in re.findall(r"\d+", v))

def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")

def main(path):
    doc = json.load(open(path, encoding="utf-8"))
    changed = []
    for e in doc["entries"]:
        vc = e.get("versionCheck")
        if not vc:
            continue
        found = None
        for url in vc.get("urls", []):
            try:
                hits = re.findall(vc["regex"], fetch(url), re.I)
            except Exception as ex:
                print(f"  {e['product']}: {url} failed ({ex})")
                continue
            hits = [h if isinstance(h, str) else h[0] for h in hits]
            if hits:
                found = max(hits, key=ver)
                break
        old = e.get("latestVersion", "")
        if not found:
            print(f"  {e['product']}: no version found (kept {old or 'unknown'})")
        elif not old or ver(found) > ver(old):
            e["latestVersion"] = found
            changed.append(f"{e['product']} {old or '?'} -> {found}")
        else:
            print(f"  {e['product']}: {found} (no change)")
    if changed:
        import datetime
        doc["updated"] = datetime.date.today().isoformat()
        json.dump(doc, open(path, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
        print("Updated: " + "; ".join(changed))
    else:
        print("No version changes.")

if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "knowledge.json")
