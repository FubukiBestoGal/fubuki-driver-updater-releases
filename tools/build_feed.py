#!/usr/bin/env python3
"""Builds driverfeed.json: the latest driver versions from vendor sites, looked up once here instead of on every
customer's PC. The app reads this file and downloads drivers straight from each vendor's own servers - nothing is
re-hosted here, only version numbers and official links.

Sources: NVIDIA's device-ID driver lookup, AMD's support pages, and ASUS / MSI / Gigabyte board support pages.
Board models come from boards.txt. Requests identify themselves honestly and are spaced out.

Usage: build_feed.py driverfeed.json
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
PCI_IDS = "https://pci-ids.ucw.cz/v2.2/pci.ids"
NV_CANARY = "2782"          # RTX 4070 Ti: if its version hasn't changed, no other GeForce driver has either
NV_FULL_EVERY_H = 20        # otherwise a full pass at most about once a day
NV_MIN_DEV = 0x1E00         # current Game Ready drivers cover Turing (RTX 20 / GTX 16) and newer
PAUSE = 0.4                 # seconds between requests to the same site

AMD_CHIPS = ["x870e", "x870", "b850", "b840", "x670e", "x670", "b650e", "b650", "a620",
             "x570", "b550", "a520", "x470", "b450", "x370", "b350", "a320"]
AMD_ADRENALIN_PAGE = "https://www.amd.com/en/support/downloads/drivers.html/graphics/radeon-rx/radeon-rx-7000-series/amd-radeon-rx-7900-xtx.html"

log_lines = []
def log(msg):
    print(msg, flush=True)
    log_lines.append(msg)

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

def iso(t):
    return t.isoformat().replace("+00:00", "Z")

def get(url, timeout=40):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")

def norm_date(s):
    s = (s or "").strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%m-%d-%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s[:19] if "T" in s else s[:10], fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return s

# ---------------- NVIDIA ----------------
def nvidia_lookup(dev):
    q = ('{"dIDa":["%s_10DE"],"osC":"10.0","osB":"","is6":"1","lg":"1033","iLp":"0","prvMd":"0","gcV":"",'
         '"gIsB":"0","dch":"1","upCRD":"0","isCRD":"0"}') % dev
    url = ("https://gfwsl.geforce.com/nvidia_web_services/controller.gfeclientcontent.NG.php/"
           "com.nvidia.services.GFEClientContent_NG.getDispDrvrByDevid/" + urllib.parse.quote(q, safe=""))
    data = json.loads(get(url))
    a = data.get("DriverAttributes") or {}
    v = a.get("Version") or ""
    if not v:
        return None
    return {"version": v, "url": a.get("DetailsURL") or "https://www.nvidia.com/en-us/drivers/"}

def nvidia_devices():
    text = get(PCI_IDS, timeout=90)
    devs, in_nv = [], False
    for line in text.splitlines():
        if line.startswith("10de "):
            in_nv = True; continue
        if in_nv and line and not line.startswith("\t") and not line.startswith("#"):
            break
        m = re.match(r"^\t([0-9a-f]{4})\s+(.*)$", line) if in_nv else None
        if m and int(m.group(1), 16) >= NV_MIN_DEV and re.search(r"GeForce|RTX|TITAN", m.group(2)):
            devs.append(m.group(1).upper())
    return sorted(set(devs))

def build_nvidia(old):
    nv = old.get("nvidia") or {"devices": {}, "lastFull": ""}
    try:
        canary = nvidia_lookup(NV_CANARY)
    except Exception as e:
        log(f"NVIDIA: canary lookup failed ({e}); keeping previous data")
        return nv
    last_full = nv.get("lastFull") or ""
    stale = True
    if last_full:
        age_h = (now() - dt.datetime.fromisoformat(last_full.replace("Z", "+00:00"))).total_seconds() / 3600
        stale = age_h >= NV_FULL_EVERY_H
    changed = canary and nv["devices"].get(NV_CANARY, {}).get("version") != canary["version"]
    if not (stale or changed):
        log(f"NVIDIA: canary unchanged at {canary['version'] if canary else '?'} - skipping full pass")
        return nv
    devs = nvidia_devices()
    log(f"NVIDIA: full pass over {len(devs)} GeForce device IDs (reason: {'new driver' if changed else 'daily refresh'})")
    out, fails = {}, 0
    for d in devs:
        try:
            r = nvidia_lookup(d)
            if r: out[d] = r
        except Exception:
            fails += 1
            if d in nv["devices"]: out[d] = nv["devices"][d]
        time.sleep(PAUSE)
    if len(out) < 0.7 * max(1, len(nv["devices"])):
        log(f"NVIDIA: only {len(out)} results (had {len(nv['devices'])}) - keeping previous data")
        return nv
    versions = sorted({v["version"] for v in out.values()})
    log(f"NVIDIA: {len(out)} devices, {fails} failed, versions seen: {', '.join(versions)}")
    return {"devices": out, "lastFull": iso(now())}

# ---------------- AMD ----------------
def build_amd(old):
    amd = old.get("amd") or {"adrenalin": None, "chipsets": {}}
    try:
        page = get(AMD_ADRENALIN_PAGE)
        m = re.search(r"adrenalin-edition-(\d+\.\d+\.\d+)", page, re.I)
        if m:
            amd["adrenalin"] = {"version": m.group(1), "url": "https://www.amd.com/en/support/download/drivers.html"}
            log(f"AMD Software: {m.group(1)}")
        else:
            log("AMD Software: version not found on page - keeping previous")
    except Exception as e:
        log(f"AMD Software: page failed ({e}) - keeping previous")
    for chip in AMD_CHIPS:
        socket = "am5" if re.match(r"^(x870|b850|b840|x670|b650|a620)", chip) else "am4"
        url = f"https://www.amd.com/en/support/downloads/drivers.html/chipsets/{socket}/{chip}.html"
        try:
            m = re.search(r"amd_chipset_software_(\d+(?:\.\d+)+)\.exe", get(url), re.I)
            if m:
                amd["chipsets"][chip] = {"version": m.group(1), "page": url}
        except Exception as e:
            log(f"AMD chipset {chip}: failed ({e})")
        time.sleep(PAUSE)
    log(f"AMD chipsets: {len(amd['chipsets'])} of {len(AMD_CHIPS)}")
    return amd

# ---------------- Boards (ports of the app's parsers) ----------------
def asus_slug(model):
    return re.sub(r"[^a-z0-9]+", "-", model.strip().lower()).strip("-")

def walk_asus(e, category, files):
    if isinstance(e, dict):
        cat = e["Name"] if isinstance(e.get("Name"), str) and "Files" in e else category
        if isinstance(e.get("Title"), str) and "Version" in e:
            du = e.get("DownloadUrl")
            url = (du.get("Global") or "") if isinstance(du, dict) else (du if isinstance(du, str) else "")
            files.append({"c": cat, "t": e["Title"], "v": e.get("Version") or "",
                          "d": norm_date(e.get("ReleaseDate") if isinstance(e.get("ReleaseDate"), str) else ""),
                          "u": url or "", "s": e.get("sha256") if isinstance(e.get("sha256"), str) else ""})
        for v in e.values():
            walk_asus(v, cat, files)
    elif isinstance(e, list):
        for x in e:
            walk_asus(x, category, files)

def asus(model, pdid="0"):
    slug = asus_slug(model)
    for host, sc in (("rog.asus.com", "rog"), ("www.asus.com", "asus")):
        url = (f"https://{host}/support/webapi/product/GetPDDrivers?website=global&model={slug}&pdid={pdid}"
               f"&mode=&cpu=&osid=52&active=&systemCode={sc}")
        try:
            files = []
            walk_asus(json.loads(get(url)), "", files)
            if files:
                return files, "https://rog.asus.com/support/download-center/"
        except Exception as e:
            log(f"  ASUS {host} failed: {e}")
    raise ValueError(f'ASUS returned no driver list for "{slug}"')

def msi_slug(model):
    return re.sub(r"\s+", "-", re.sub(r"\(.*?\)", "", model).strip())

def msi(model):
    slug = msi_slug(model)
    url = f"https://www.msi.com/api/v1/product/support/panel?product={urllib.parse.quote(slug)}&type=driver&os=Win11%2064"
    data = json.loads(get(url))
    files = []
    dl = ((data.get("result") or {}).get("downloads")) if isinstance(data.get("result"), dict) else None
    for cat, items in (dl or {}).items():
        if not isinstance(items, list): continue
        for it in items:
            s = lambda k: it.get(k) if isinstance(it.get(k), str) else ""
            sha = (re.search(r"[0-9a-fA-F]{64}", s("download_sha256")) or [""])[0]
            files.append({"c": cat, "t": s("download_title"), "v": s("download_version"),
                          "d": norm_date(s("download_release")), "u": s("download_url"), "s": sha})
    if not files:
        raise ValueError(f'MSI returned no driver list for "{slug}"')
    return files, f"https://www.msi.com/Motherboard/{slug}/support#driver"

GIGA_ROW = re.compile(r'support-item-desc">([^<]+)</span>.*?item-version"[^>]*>([^<]*)</td>.*?item-os"[^>]*>([^<]*)</td>'
                      r'.*?item-date"[^>]*>([^<]*)</td>.*?href="(https://download\.gigabyte\.com/[^"]+)"', re.S)

def gigabyte(model):
    base = re.sub(r"\s+", "-", re.sub(r"\(.*?\)", "", model).strip())
    slugs = [base] + [f"{base}-rev-{r}" for r in ("10", "10-11", "11", "12", "1x")]
    for slug in slugs:
        page = f"https://www.gigabyte.com/Motherboard/{slug}/support"
        try:
            text = get(page)
        except Exception:
            continue
        files = []
        for sec in re.finditer(r"<h2>([^<]+)</h2>\s*<table>(.*?)</table>", text, re.S):
            cat = html.unescape(sec.group(1).strip())
            for row in GIGA_ROW.finditer(sec.group(2)):
                if "Windows 11" not in row.group(3): continue
                files.append({"c": cat, "t": html.unescape(row.group(1).strip()), "v": row.group(2).strip(),
                              "d": norm_date(row.group(4)), "u": html.unescape(row.group(5)), "s": ""})
        if files:
            return files, page + "#support-dl-driver"
        time.sleep(PAUSE)
    raise ValueError(f'Gigabyte support page not found for "{base}"')

def board_key(maker, model):
    return maker.lower() + "|" + re.sub(r"\s+", " ", model.strip().lower())

def reported(kind):
    """Boards or PC models reported by opted-in copies of the app (when the report service is set up)."""
    url, key = os.environ.get("FUBUKI_REPORTS_URL", ""), os.environ.get("FUBUKI_REPORTS_KEY", "")
    if not (url and key):
        return []
    try:
        req = urllib.request.Request(url.rstrip("/") + "/v1/ids", headers={"Authorization": "Bearer " + key, "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=40) as r:
            return list(json.loads(r.read()).get(kind, []))
    except Exception as e:
        log(f"Reported {kind} unavailable: {e}")
        return []

def build_boards(old, boards_file):
    boards = dict(old.get("boards") or {})
    lines = list(open(boards_file, encoding="utf-8")) if os.path.exists(boards_file) else []
    lines += reported("boards")
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        if not line or "|" not in line: continue
        maker, model = [x.strip() for x in line.split("|", 1)]
        key = board_key(maker, model)
        try:
            if maker.lower() == "asus": files, page = asus(model)
            elif maker.lower() in ("msi", "gigabyte"): continue   # refused from GitHub; the home runner covers these
            else:
                log(f"Board {line}: unknown maker"); continue
            boards[key] = {"page": page, "checked": iso(now()), "files": files}
            log(f"Board {maker} {model}: {len(files)} downloads")
        except Exception as e:
            log(f"Board {maker} {model}: failed ({e}) - keeping previous" if key in boards else f"Board {maker} {model}: failed ({e})")
        time.sleep(PAUSE)
    return boards

def merge_home(feed, here):
    """MSI, Gigabyte and AMD refuse GitHub's data centre, so the home runner (on Justyn's PC) looks them up and
    publishes homefeed.json; its results are merged here while they're less than 3 days old."""
    path = os.path.join(here, "homefeed.json")
    if not os.path.exists(path):
        return
    try:
        home = json.load(open(path, encoding="utf-8-sig"))
        age = now() - dt.datetime.fromisoformat(home["generated"].replace("Z", "+00:00"))
        if age.total_seconds() > 3 * 86400:
            log(f"homefeed.json is {age.days} days old - not merged")
            return
        amd = home.get("amd") or {}
        if amd.get("adrenalin"): feed["amd"]["adrenalin"] = amd["adrenalin"]
        feed["amd"]["chipsets"].update(amd.get("chipsets") or {})
        feed["boards"].update(home.get("boards") or {})
        feed["home"] = {"generated": home["generated"], "boards": len(home.get("boards") or {}), "problems": len(home.get("errors") or [])}
        log(f"Merged home runner results from {home['generated']}: {len(home.get('boards') or {})} boards, {len(amd.get('chipsets') or {})} AMD chipsets")
    except Exception as e:
        log(f"homefeed.json unreadable: {e}")

def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "driverfeed.json"
    here = os.path.dirname(os.path.abspath(out_path))
    old = {}
    if os.path.exists(out_path):
        try: old = json.load(open(out_path, encoding="utf-8"))
        except Exception: old = {}
    feed = {
        "version": 1,
        "generated": iso(now()),
        "nvidia": build_nvidia(old),
        "amd": old.get("amd") or {"adrenalin": None, "chipsets": {}},   # AMD blocks GitHub; the home runner supplies it
        "boards": build_boards(old, os.path.join(here, "boards.txt")),
        # Address of the opt-in device-report service (service/endpoint.txt); the app stays quiet while it's empty.
        "reportUrl": open(os.path.join(here, "service", "endpoint.txt")).read().strip() if os.path.exists(os.path.join(here, "service", "endpoint.txt")) else "",
    }
    merge_home(feed, here)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(feed, f, indent=1, ensure_ascii=False, sort_keys=True)
    print(f"Wrote {out_path}: {len(feed['nvidia'].get('devices', {}))} NVIDIA devices, "
          f"{len(feed['amd'].get('chipsets', {}))} AMD chipsets, {len(feed['boards'])} boards")

if __name__ == "__main__":
    main()
