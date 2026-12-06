#!/usr/bin/env python3
"""Daily PC-maker driver lists for the feed: Dell, HP and Lenovo, per model.

Each model's official driver catalog is read here (instead of on every customer's PC) and reduced to the drivers for
that model, with the hardware IDs each driver is for. The app matches those IDs against its own devices. Output:
oem/<maker>-<id>-w<10|11>[-<release>].json. Models come from oem_models.txt plus those opted-in apps report.
Downloads are still the makers' own links; nothing is re-hosted.

Model keys:  Dell|<system SKU>|11   HP|<platform ID>|11|<release e.g. 24H2>   Lenovo|<machine type>|11
"""
import datetime as dt
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_feed import UA, reported  # same honest name and report service

REFRESH_H = 22
PAUSE = 0.3

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)

def iso(t):
    return t.isoformat().replace("+00:00", "Z")

def get_bytes(url, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def expand_cab(data, want):
    with tempfile.TemporaryDirectory() as d:
        cab = os.path.join(d, "x.cab")
        open(cab, "wb").write(data)
        subprocess.run(["cabextract", "-q", "-d", d, cab], check=True)
        for f in os.listdir(d):
            if f.lower() == want.lower() or (f.lower().endswith(".xml") and want == "*"):
                return open(os.path.join(d, f), "rb").read()
    raise ValueError(f"{want} not in cab")

def local(tag):
    return tag.split("}", 1)[-1]

def date_of(s):
    try: return dt.datetime.fromisoformat((s or "")[:10]).strftime("%Y-%m-%d")
    except ValueError: return ""

# ---------------- Dell ----------------
_dell_xml = None
def dell(sku, win11):
    global _dell_xml
    if _dell_xml is None:
        _dell_xml = expand_cab(get_bytes("https://downloads.dell.com/catalog/CatalogPC.cab"), "CatalogPC.xml")
    out, base = [], "https://downloads.dell.com/"
    want_os = "Windows 11" if win11 else "Windows 10"
    import io
    for ev, el in ET.iterparse(io.BytesIO(_dell_xml), events=("start", "end")):
        tag = local(el.tag)
        if ev == "start" and tag == "Manifest" and el.get("baseLocation"):
            base = "https://" + el.get("baseLocation").rstrip("/") + "/"
        if ev != "end" or tag != "SoftwareComponent":
            continue
        try:
            ct = next((c for c in el if local(c.tag) == "ComponentType"), None)
            if ct is None or ct.get("value") != "DRVR": continue
            if not any(local(m.tag) == "Model" and (m.get("systemID") or "").upper() == sku for m in el.iter()): continue
            if not any(local(o.tag) == "OperatingSystem" and o.get("osArch") == "x64" and want_os.lower() in "".join(o.itertext()).lower() for o in el.iter()): continue
            hw = []
            for p in el.iter():
                if local(p.tag) != "PCIInfo": continue
                ven, dev, sv, sd = p.get("vendorID", ""), p.get("deviceID", ""), p.get("subVendorID", ""), p.get("subDeviceID", "")
                if ven and dev:
                    hw.append((f"PCI\\VEN_{ven}&DEV_{dev}&SUBSYS_{sd}{sv}" if sv and sd else f"PCI\\VEN_{ven}&DEV_{dev}").upper())
            if not hw: continue
            name = next(("".join(d.itertext()) for n in el if local(n.tag) == "Name" for d in n if local(d.tag) == "Display"), "")
            cat = next(("".join(d.itertext()) for n in el if local(n.tag) == "Category" for d in n if local(d.tag) == "Display"), "")
            out.append({"t": name.split(",")[0].strip(), "v": el.get("vendorVersion", ""), "d": date_of(el.get("releaseDate")),
                        "u": base + el.get("path", ""), "s": "", "m": el.get("hashMD5", ""), "c": cat, "hw": sorted(set(hw)), "mode": "prefix"})
        finally:
            el.clear()
    return out

# ---------------- HP ----------------
_hp_platforms = None
def hp(board, win11, release):
    global _hp_platforms
    if _hp_platforms is None:
        _hp_platforms = ET.fromstring(expand_cab(get_bytes("https://hpia.hpcloud.hp.com/ref/platformList.cab"), "platformList.xml"))
    oses = []
    for p in _hp_platforms.iter("Platform"):
        if not any((s.text or "").strip().upper() == board for s in p.findall("SystemID")): continue
        for o in p.findall("OS"):
            if (o.findtext("IsWindows11") or "").lower() != ("true" if win11 else "false"): continue
            v = o.findtext("OSReleaseIdFilename") or o.findtext("OSReleaseId") or ""
            if v: oses.append(v)
    if not oses:
        raise ValueError(f"HP doesn't list platform {board}")
    pick = next((v for v in oses if v.upper() == release), sorted(set(oses), key=str.upper)[-1])
    ref = f"{board.lower()}_64_{'11' if win11 else '10'}.0.{pick.lower()}"
    doc = ET.fromstring(expand_cab(get_bytes(f"https://hpia.hpcloud.hp.com/ref/{board.lower()}/{ref}.cab"), ref + ".xml"))
    updates = {}
    for u in doc.iter("UpdateInfo"):
        if u.findtext("Id"): updates.setdefault(u.findtext("Id"), u)
    by_url = {}
    for d in doc.iter("Device"):
        hwid = (d.findtext("HardwareId") or "").strip().upper()
        if "\\" not in hwid: continue
        for ref_el in d.iter("UpdateInfo"):
            u = updates.get(ref_el.get("IdRef") or "")
            if u is None or not (u.findtext("Category") or "").lower().startswith("driver"): continue
            url = u.findtext("Url") or ""
            if url and not url.startswith("http"): url = "https://" + url
            e = by_url.setdefault(url, {"t": u.findtext("Name") or "", "v": u.findtext("Version") or "", "d": date_of(u.findtext("DateReleased")),
                                        "u": url, "s": u.findtext("SHA256") or "", "m": u.findtext("MD5") or "", "c": u.findtext("Category") or "", "hw": [], "mode": "either"})
            if hwid not in e["hw"]: e["hw"].append(hwid)
    if not by_url:
        tags = {}
        for e in doc.iter(): tags[local(e.tag)] = tags.get(local(e.tag), 0) + 1
        print(f"  HP {ref}: no drivers matched")
        dv = next(doc.iter("Device"), None); up = next((u for u in doc.iter("UpdateInfo") if u.findtext("Id")), None)
        print("  SAMPLE DEVICE:", " ".join(ET.tostring(dv, encoding="unicode").split())[:1500] if dv is not None else None)
        print("  SAMPLE UPDATE:", " ".join(ET.tostring(up, encoding="unicode").split())[:1500] if up is not None else None)
    return list(by_url.values())

# ---------------- Lenovo ----------------
def lenovo(mt, win11):
    try: cat = get_bytes(f"https://download.lenovo.com/catalog/{mt}_Win{11 if win11 else 10}.xml").decode("utf-8-sig")
    except Exception:
        if not win11: raise
        cat = get_bytes(f"https://download.lenovo.com/catalog/{mt}_Win10.xml").decode("utf-8-sig")
    out = []
    for p in ET.fromstring(cat).iter("package"):
        url = (p.findtext("location") or "").strip(); category = p.findtext("category") or ""
        if not url.startswith("http") or re.search("BIOS|Firmware", category, re.I): continue
        try:
            pkg = ET.fromstring(get_bytes(url, 40).decode("utf-8-sig"))
        except Exception:
            continue
        time.sleep(PAUSE)
        for drv in (pkg.find("DetectInstall") or ET.Element("x")).iter("_Driver"):
            hw = [h.text.strip().upper() for h in drv.findall("HardwareID") if h.text and h.text.strip()]
            ver = (drv.findtext("Version") or "").rstrip("^").strip()
            if not hw or not ver: continue
            title_el = pkg.find("Title")
            title = (title_el.findtext("Desc") if title_el is not None else None) or pkg.get("name", "")
            inst = pkg.find("Files/Installer/File")
            exe = inst.findtext("Name") if inst is not None else ""
            base = url[: url.rfind("/") + 1]
            out.append({"t": title, "v": ver, "d": date_of(pkg.findtext("ReleaseDate")), "u": base + exe if exe else url,
                        "s": inst.findtext("CRC") if inst is not None else "", "m": "", "c": category, "hw": sorted(set(hw)), "mode": "prefix"})
            break
    return out

def file_name(maker, ident, os_, rel=""):
    return f"{maker.lower()}-{ident.lower()}-w{os_}" + (f"-{rel.lower()}" if rel else "") + ".json"

def main():
    root = sys.argv[1] if len(sys.argv) > 1 else "."
    out_dir = os.path.join(root, "oem"); os.makedirs(out_dir, exist_ok=True)
    models = set()
    seed = os.path.join(root, "oem_models.txt")
    if os.path.exists(seed):
        models |= {l.split("#", 1)[0].strip() for l in open(seed, encoding="utf-8") if l.split("#", 1)[0].strip()}
    models |= set(reported("oem"))
    done = 0
    for m in sorted(models):
        parts = m.split("|")
        maker = parts[0]
        try:
            name = file_name(maker, parts[1], parts[2], parts[3] if maker == "HP" and len(parts) > 3 else "")
            path = os.path.join(out_dir, name)
            if os.path.exists(path):
                age = now() - dt.datetime.fromisoformat(json.load(open(path))["generated"].replace("Z", "+00:00"))
                if age.total_seconds() < REFRESH_H * 3600: continue
            win11 = parts[2] == "11"
            entries = (dell(parts[1].upper(), win11) if maker == "Dell" else
                       hp(parts[1].upper(), win11, parts[3].upper() if len(parts) > 3 else "") if maker == "HP" else
                       lenovo(parts[1].upper(), win11) if maker == "Lenovo" else None)
            if entries is None: continue
            json.dump({"generated": iso(now()), "model": m, "entries": entries}, open(path, "w"), separators=(",", ":"))
            print(f"{m}: {len(entries)} drivers"); done += 1
        except Exception as e:
            print(f"{m}: failed ({e})")
    print(f"OEM: {len(models)} models known, {done} refreshed")

if __name__ == "__main__":
    main()
