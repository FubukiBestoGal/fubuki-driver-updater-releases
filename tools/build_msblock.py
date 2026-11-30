#!/usr/bin/env python3
"""Turns Microsoft's vulnerable driver blocklist (DriverPolicy_Enforced.xml) into msblock.json for Fubuki.

Only the kernel-mode signing scenario (131) is used. Output:
  hashes   - Authenticode SHA1/SHA256 file hashes Microsoft denies, with the file name they belong to
  files    - file-name/version rules with no signer condition
  signers  - denied signers: certificate TBS hash, optional publisher, and the file attributes they apply to
"""
import datetime, json, sys, xml.etree.ElementTree as ET

NS = {"s": "urn:schemas-microsoft-com:sipolicy"}

def tag(e): return e.tag.split("}")[1]

def main(src, dst):
    root = ET.parse(src).getroot()
    rules = {e.get("ID"): e for e in root.find("s:FileRules", NS)}
    signers = {e.get("ID"): e for e in root.find("s:Signers", NS)}

    kernel = None
    for sc in root.find("s:SigningScenarios", NS):
        if sc.get("Value") == "131":
            kernel = sc
    if kernel is None:
        sys.exit("no kernel signing scenario found")

    def attrib(e):
        out = {}
        for k, name in (("FileName", "fileName"), ("InternalName", "internalName"),
                        ("FileDescription", "fileDescription"), ("ProductName", "productName")):
            if e.get(k): out[name] = e.get(k)
        out["min"] = e.get("MinimumFileVersion", "0.0.0.0")
        if e.get("MaximumFileVersion"): out["max"] = e.get("MaximumFileVersion")
        return out

    hashes, files = [], []
    rule_ids = [r.get("RuleID") for r in kernel.iter() if tag(r) == "FileRuleRef"]
    # Some policies don't reference hash rules from the scenario; fall back to every Deny rule.
    if not rule_ids:
        rule_ids = [i for i, e in rules.items() if tag(e) == "Deny"]
    for rid in rule_ids:
        e = rules.get(rid)
        if e is None or tag(e) != "Deny":
            continue
        friendly = e.get("FriendlyName", "")
        if e.get("Hash"):
            if "Page" in friendly:         # page hashes need per-page hashing; whole-file hashes are enough here
                continue
            name = friendly.split("\\")[0].split(" Hash")[0].strip()
            hashes.append({"h": e.get("Hash").upper(), "name": name})
        elif e.get("FileName"):
            files.append(attrib(e))

    out_signers = []
    for ds in kernel.iter():
        if tag(ds) != "DeniedSigner":
            continue
        s = signers.get(ds.get("SignerId"))
        if s is None:
            continue
        entry = {"name": s.get("Name", ""), "tbs": [], "attribs": []}
        for ch in s:
            t = tag(ch)
            if t == "CertRoot" and ch.get("Type") == "TBS":
                entry["tbs"].append(ch.get("Value").upper())
            elif t == "CertPublisher":
                entry["publisher"] = ch.get("Value")
            elif t == "CertOemID":
                entry["oemId"] = ch.get("Value")
            elif t == "FileAttribRef":
                a = rules.get(ch.get("RuleID"))
                if a is not None:
                    entry["attribs"].append(attrib(a))
        if entry["tbs"]:
            out_signers.append(entry)

    doc = {
        "source": "Microsoft recommended driver block rules (https://aka.ms/VulnerableDriverBlockList)",
        "policyVersion": (root.findtext("s:VersionEx", default="", namespaces=NS) or ""),
        "updated": datetime.date.today().isoformat(),
        "hashes": hashes, "files": files, "signers": out_signers,
    }
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(doc, f, separators=(",", ":"))
    print(f"policy {doc['policyVersion']}: {len(hashes)} hashes, {len(files)} file rules, {len(out_signers)} signers")

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
