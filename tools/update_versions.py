#!/usr/bin/env python3
"""Daily: refresh latestVersion for knowledge.json entries that have a versionCheck.

versionCheck = {"winget": "Publisher.Package", "urls": [...], "regex": "...one capture group...", "parts": 3}
  winget - read the version folders of the package in microsoft/winget-pkgs (most reliable; vendor sites often block bots)
  urls/regex - fallback: scrape vendor pages
  parts - keep only the first N version parts, to match how the app reports its version (e.g. 4.6.6, not 4.6.6.16757)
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

def winget_version(pkg):
    import os
    publisher, _, name = pkg.partition(".")
    path = f"manifests/{publisher[0].lower()}/{publisher}/{name.replace('.', '/')}"
    req = urllib.request.Request(f"https://api.github.com/repos/microsoft/winget-pkgs/contents/{path}",
                                 headers={"User-Agent": "fubuki-data-bot", "Accept": "application/vnd.github+json"})
    tok = os.environ.get("GITHUB_TOKEN")
    if tok: req.add_header("Authorization", f"Bearer {tok}")
    with urllib.request.urlopen(req, timeout=30) as r:
        items = json.load(r)
    vers = [i["name"] for i in items if i.get("type") == "dir" and re.fullmatch(r"\d+(\.\d+)+", i["name"])]
    return max(vers, key=ver) if vers else None

def main(path):
    doc = json.load(open(path, encoding="utf-8"))
    changed = []
    for e in doc["entries"]:
        vc = e.get("versionCheck")
        if not vc:
            continue
        found = None
        if vc.get("winget"):
            try:
                found = winget_version(vc["winget"])
            except Exception as ex:
                print(f"  {e['product']}: winget {vc['winget']} failed ({ex})")
        for url in ([] if found else vc.get("urls", [])):
            try:
                hits = re.findall(vc["regex"], fetch(url), re.I)
            except Exception as ex:
                print(f"  {e['product']}: {url} failed ({ex})")
                continue
            hits = [h if isinstance(h, str) else h[0] for h in hits]
            if hits:
                found = max(hits, key=ver)
                break
        if found and vc.get("parts"):
            found = ".".join(found.split(".")[:int(vc["parts"])])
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
