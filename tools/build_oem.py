#!/usr/bin/env python3
"""Daily PC-maker driver lists for the feed: Dell, HP and Lenovo — every model their official catalogs list.

Each maker's catalog is read here once a day (instead of on every customer's PC) and reduced to one driver list per
model, with the hardware IDs each driver is for. The app matches those IDs against its own devices.

Coverage: every Dell model in CatalogPC (Windows 10 and 11), every HP platform in HP Image Assistant's list (Windows 11
releases from 23H2 on, plus Windows 10 22H2), every Lenovo ThinkPad / ThinkCentre / ThinkStation machine type with
Windows 11 support. Models reported by opted-in apps are added on top. These catalogs are the makers' business-line
catalogs; consumer lines they don't publish this way (e.g. HP Pavilion, Lenovo IdeaPad) are covered by the Catalog feed.

Output (small, and only rewritten when something really changes):
  oem/index.json            {"generated", "models": {"dell-0b0f-w11": ["b/<hash>.json.gz", "<checked date>"], ...}}
  oem/b/<hash>.json.gz      {"entries": [...]}  — named by content, so models with identical lists share one file
Downloads are still the makers' own links; nothing is re-hosted.
"""
import concurrent.futures as cf
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_feed import UA, reported  # same honest name and report service

WORKERS = 6           # parallel requests per maker — polite, and well inside what these CDNs serve
KEEP_DAYS = 3         # a model that fails to refresh keeps its last list this long (the app's own limit too)
HP_MIN_W11 = "23H2"   # oldest Windows 11 release HP lists still get built for
CACHE = os.environ.get("FUBUKI_OEM_CACHE", os.path.join(tempfile.gettempdir(), "fubuki-oem-cache"))

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

def iso(t):
    return t.isoformat().replace("+00:00", "Z")

def log(msg):
    print(msg, flush=True)

def get_bytes(url, timeout=120, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410) or i == tries - 1: raise
        except Exception:
            if i == tries - 1: raise
        time.sleep(2 * (i + 1))

def get_cached(url, timeout=40):
    """For files whose content never changes at a given URL (Lenovo package descriptors carry the version in the name)."""
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(path):
        return open(path, "rb").read()
    data = get_bytes(url, timeout)
    open(path, "wb").write(data)
    return data

def expand_cab(data, want):
    with tempfile.TemporaryDirectory() as d:
        cab = os.path.join(d, "x.cab")
        open(cab, "wb").write(data)
        subprocess.run(["cabextract", "-q", "-d", d, cab], check=True, stderr=subprocess.DEVNULL)
        for f in os.listdir(d):
            if f.lower() == want.lower():
                return open(os.path.join(d, f), "rb").read()
    raise ValueError(f"{want} not in cab")

def local(tag):
    return tag.split("}", 1)[-1]

def date_of(s):
    try: return dt.datetime.fromisoformat((s or "")[:10]).strftime("%Y-%m-%d")
    except ValueError: return ""

def key_of(maker, ident, os_, rel=""):
    return f"{maker.lower()}-{ident.lower()}-w{os_}" + (f"-{rel.lower()}" if rel else "")

def rel_rank(r):
    """'22H2' -> 222, '24H2' -> 242; anything odd sorts first."""
    m = re.fullmatch(r"(\d\d)H(\d)", (r or "").upper())
    return int(m.group(1)) * 10 + int(m.group(2)) if m else 0

# ---------------- Dell: one pass over CatalogPC builds every model ----------------
def dell_all(only=None):
    xml = expand_cab(get_bytes("https://downloads.dell.com/catalog/CatalogPC.cab"), "CatalogPC.xml")
    lists, base = {}, "https://downloads.dell.com/"
    for ev, el in ET.iterparse(io.BytesIO(xml), events=("start", "end")):
        tag = local(el.tag)
        if ev == "start":
            if tag == "Manifest" and el.get("baseLocation"):
                base = "https://" + el.get("baseLocation").rstrip("/") + "/"
            continue
        if tag != "SoftwareComponent":
            continue
        try:
            ct = next((c for c in el if local(c.tag) == "ComponentType"), None)
            if ct is None or ct.get("value") != "DRVR": continue
            oses = set()
            for o in el.iter():
                if local(o.tag) == "OperatingSystem" and o.get("osArch") == "x64":
                    text = "".join(o.itertext()).lower()
                    if "windows 11" in text: oses.add("11")
                    elif "windows 10" in text: oses.add("10")
            if not oses: continue
            skus = {(m.get("systemID") or "").upper() for m in el.iter() if local(m.tag) == "Model" and m.get("systemID")}
            if only is not None: skus &= only
            if not skus: continue
            hw = []
            for p in el.iter():
                if local(p.tag) != "PCIInfo": continue
                ven, dev, sv, sd = p.get("vendorID", ""), p.get("deviceID", ""), p.get("subVendorID", ""), p.get("subDeviceID", "")
                if ven and dev:
                    hw.append((f"PCI\\VEN_{ven}&DEV_{dev}&SUBSYS_{sd}{sv}" if sv and sd else f"PCI\\VEN_{ven}&DEV_{dev}").upper())
            if not hw: continue
            name = next(("".join(d.itertext()) for n in el if local(n.tag) == "Name" for d in n if local(d.tag) == "Display"), "")
            cat = next(("".join(d.itertext()) for n in el if local(n.tag) == "Category" for d in n if local(d.tag) == "Display"), "")
            entry = {"t": name.split(",")[0].strip(), "v": el.get("vendorVersion", ""), "d": date_of(el.get("releaseDate")),
                     "u": base + el.get("path", ""), "s": "", "m": el.get("hashMD5", ""), "c": cat, "hw": sorted(set(hw)), "mode": "prefix"}
            for sku in skus:
                for o in oses:
                    lists.setdefault(key_of("Dell", sku, o), []).append(entry)
        finally:
            el.clear()
    return lists

# ---------------- HP: platformList, then one reference file per platform and release ----------------
def hp_targets(platforms, wanted=None):
    """(platform id, '10'|'11', release) for every platform HP lists, or just the wanted keys."""
    out = []
    for p in platforms.iter("Platform"):
        for sid in {(s.text or "").strip().upper() for s in p.findall("SystemID")} - {""}:
            rels = {"10": set(), "11": set()}
            for o in p.findall("OS"):
                v = (o.findtext("OSReleaseIdFilename") or o.findtext("OSReleaseId") or "").upper()
                if v: rels["11" if (o.findtext("IsWindows11") or "").lower() == "true" else "10"].add(v)
            for os_, vs in rels.items():
                if wanted is not None:
                    vs = {v for v in vs if key_of("HP", sid, os_, v) in wanted}
                elif os_ == "11":
                    vs = {v for v in vs if rel_rank(v) >= rel_rank(HP_MIN_W11)}
                else:
                    vs = {max(vs, key=rel_rank)} if vs else set()
                out += [(sid, os_, v) for v in vs]
    return out

def hp_one(board, os_, rel):
    ref = f"{board.lower()}_64_{os_}.0.{rel.lower()}"
    doc = ET.fromstring(expand_cab(get_bytes(f"https://hpia.hpcloud.hp.com/ref/{board.lower()}/{ref}.cab"), ref + ".xml"))
    updates = {}
    for u in doc.iter("UpdateInfo"):
        if u.findtext("Id"): updates.setdefault(u.findtext("Id"), u)
    by_url = {}
    for d in doc.iter("Device"):
        # A reference file describes a sample PC: HardwareId is often empty, so fall back to the device instance ID
        # without its instance part ("PCI\VEN_8086&DEV_A0E8&SUBSYS_8AB8103C&REV_20\3&11583659&0&A8" -> first two parts).
        hwid = (d.findtext("HardwareId") or "").strip().upper()
        if not hwid:
            hwid = "\\".join((d.findtext("DeviceId") or "").strip().upper().split("\\")[:2])
        if "\\" not in hwid: continue
        for ref_el in d.iter("UpdateInfo"):
            u = updates.get(ref_el.get("IdRef") or "")
            if u is None or not (u.findtext("Category") or "").lower().startswith("driver"): continue
            url = u.findtext("Url") or ""
            if url and not url.startswith("http"): url = "https://" + url
            e = by_url.setdefault(url, {"t": u.findtext("Name") or "", "v": u.findtext("Version") or "", "d": date_of(u.findtext("DateReleased")),
                                        "u": url, "s": u.findtext("SHA256") or "", "m": u.findtext("MD5") or "", "c": u.findtext("Category") or "", "hw": [], "mode": "either"})
            if hwid not in e["hw"]: e["hw"].append(hwid)
    for e in by_url.values(): e["hw"].sort()
    return list(by_url.values())

def hp_all(wanted=None):
    platforms = ET.fromstring(expand_cab(get_bytes("https://hpia.hpcloud.hp.com/ref/platformList.cab"), "platformList.xml"))
    targets = hp_targets(platforms, wanted)
    lists, failed = {}, 0
    with cf.ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(hp_one, *t): t for t in targets}
        for f in cf.as_completed(futs):
            b, o, r = futs[f]
            try: lists[key_of("HP", b, o, r)] = f.result()
            except Exception: failed += 1
    log(f"HP: {len(targets)} platform/release lists tried, {len(lists)} built, {failed} not published by HP")
    return lists

# ---------------- Lenovo: per model (machine types of one model share a catalog) ----------------
_pkg_lock = threading.Lock()
_pkg = {}

def lenovo_package(url):
    with _pkg_lock:
        if url in _pkg: return _pkg[url]
    try:
        pkg = ET.fromstring(get_cached(url).decode("utf-8-sig"))
    except Exception:
        pkg = None
    result = None
    if pkg is not None:
        detect = pkg.find("DetectInstall")
        for drv in (detect.iter("_Driver") if detect is not None else []):
            hw = [h.text.strip().upper() for h in drv.findall("HardwareID") if h.text and h.text.strip()]
            ver = (drv.findtext("Version") or "").rstrip("^").strip()
            if not hw or not ver: continue
            title_el = pkg.find("Title")
            title = (title_el.findtext("Desc") if title_el is not None else None) or pkg.get("name", "")
            inst = pkg.find("Files/Installer/File")
            exe = inst.findtext("Name") if inst is not None else ""
            base = url[: url.rfind("/") + 1]
            result = {"t": title, "v": ver, "d": date_of(pkg.findtext("ReleaseDate")), "u": base + exe if exe else url,
                      "s": inst.findtext("CRC") if inst is not None else "", "m": "", "hw": sorted(set(hw)), "mode": "prefix"}
            break
    with _pkg_lock:
        _pkg[url] = result
    return result

def lenovo_model(types, os_):
    cat = None
    for mt in types:
        try:
            cat = get_bytes(f"https://download.lenovo.com/catalog/{mt}_Win{os_}.xml", 60, tries=2).decode("utf-8-sig"); break
        except Exception:
            continue
    if cat is None:
        raise ValueError("no catalog")
    out = []
    for p in ET.fromstring(cat).iter("package"):
        url = (p.findtext("location") or "").strip(); category = p.findtext("category") or ""
        if not url.startswith("http") or re.search("BIOS|Firmware", category, re.I): continue
        e = lenovo_package(url)
        if e: out.append(dict(e, c=category))
    return out

def lenovo_all(wanted_types=None):
    models = ET.fromstring(get_bytes("https://download.lenovo.com/cdrt/td/catalogv2.xml"))
    groups = []
    for m in models.iter("Model"):
        types = [t.text.strip().upper() for t in m.findall("Types/Type") if t.text and t.text.strip()]
        if not types: continue
        if wanted_types is not None:
            types = [t for t in types if t in wanted_types]
            if not types: continue
        elif not any(s.get("os") == "win11" for s in m.findall("SCCM")):
            continue
        groups.append(types)
    lists, failed = {}, 0
    with cf.ThreadPoolExecutor(WORKERS) as pool:
        futs = {pool.submit(lenovo_model, types, "11"): types for types in groups}
        for f in cf.as_completed(futs):
            try:
                entries = f.result()
                for mt in futs[f]: lists[key_of("Lenovo", mt, "11")] = entries
            except Exception:
                failed += 1
    log(f"Lenovo: {len(groups)} models ({sum(map(len, groups))} machine types) tried, {len(groups) - failed} built, {len(_pkg)} packages read")
    return lists

def lenovo_reported(keys):
    """Reported Lenovo machine types the catalog index doesn't list, and Windows 10 ones — one by one."""
    lists = {}
    for k in keys:
        _, mt, os_ = k.split("-")[:3]
        try: lists[k] = lenovo_model([mt.upper()], os_[1:])
        except Exception: pass
    return lists

# ---------------- Output ----------------
def blob_name(entries):
    entries = sorted(entries, key=lambda e: (e["u"], e["v"]))
    raw = json.dumps({"entries": entries}, separators=(",", ":"), sort_keys=True).encode()
    return "b/" + hashlib.sha256(raw).hexdigest()[:20] + ".json.gz", raw

def write(out_dir, lists, keep_from):
    t = now()
    os.makedirs(os.path.join(out_dir, "b"), exist_ok=True)
    models = {}
    for key, entries in lists.items():
        if not entries: continue   # an empty list helps nobody; the app falls back as if not covered
        name, raw = blob_name(entries)
        path = os.path.join(out_dir, name)
        if not os.path.exists(path):
            open(path, "wb").write(gzip.compress(raw, 9, mtime=0))
        models[key] = [name, iso(t)[:10]]
    kept = 0
    for key, (name, checked) in keep_from.items():
        if key in models: continue
        age = t.date() - dt.date.fromisoformat(checked)
        if age.days < KEEP_DAYS and os.path.exists(os.path.join(out_dir, name)):
            models[key] = [name, checked]; kept += 1
    json.dump({"generated": iso(t), "models": dict(sorted(models.items()))}, open(os.path.join(out_dir, "index.json"), "w"), separators=(",", ":"))
    used = {v[0] for v in models.values()}
    removed = 0
    for f in os.listdir(os.path.join(out_dir, "b")):
        if "b/" + f not in used:
            os.remove(os.path.join(out_dir, "b", f)); removed += 1
    for f in os.listdir(out_dir):   # the old one-file-per-model layout
        if f.endswith(".json") and f != "index.json":
            os.remove(os.path.join(out_dir, f))
    log(f"OEM index: {len(models)} models ({kept} kept from earlier runs), {len(used)} distinct lists, {removed} old lists removed")

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out_dir = os.path.join(root, "oem")
    os.makedirs(out_dir, exist_ok=True)
    try: old = json.load(open(os.path.join(out_dir, "index.json")))["models"]
    except Exception: old = {}

    extra = set()   # seeds + reported models, as index keys
    seed = os.path.join(root, "oem_models.txt")
    lines = [l.split("#", 1)[0].strip() for l in open(seed, encoding="utf-8")] if os.path.exists(seed) else []
    for m in lines + list(reported("oem")):
        p = m.split("|")
        if len(p) >= 3 and p[0] in ("Dell", "HP", "Lenovo"):
            extra.add(key_of(p[0], p[1], p[2], p[3] if p[0] == "HP" and len(p) > 3 else ""))

    lists = {}
    for name, fn in (("Dell", dell_all), ("HP", hp_all), ("Lenovo", lenovo_all)):
        try:
            started = time.time()
            got = fn()
            lists.update(got)
            log(f"{name}: {len(got)} model lists in {time.time() - started:.0f}s")
        except Exception as e:
            log(f"{name}: failed ({e}) — earlier lists kept for {KEEP_DAYS} days")
    missing_hp = {k for k in extra if k.startswith("hp-") and k not in lists}
    if missing_hp:
        lists.update(hp_all(missing_hp))
    missing_lenovo = {k for k in extra if k.startswith("lenovo-") and k not in lists}
    if missing_lenovo:
        lists.update(lenovo_reported(missing_lenovo))
    write(out_dir, lists, old)

if __name__ == "__main__":
    main()
