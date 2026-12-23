#!/usr/bin/env python3
"""Refresh site/bills.js from the Washington Legislature's public web services.

Standard library only. If the service fails or returns far fewer bills than
before, the script exits with an error and leaves the existing data alone.
"""
import datetime, json, os, re, sys, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

BASE = "https://wslwebservices.leg.wa.gov/"
BIENNIUM, SINCE = "2027-28", "2026-12-01"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "site", "bills.js")
TOPICS = os.path.join(ROOT, "scripts", "topics.json")
KINDS = {"B", "JM", "JR", "CR"}  # bills, joint memorials, joint and concurrent resolutions

# First match wins. Only used for bills that are not in topics.json.
RULES = [
    ("G", r"firearm|\bguns?\b|ammunition|bear arms|silencer"),
    ("I", r"artificial intelligence|data privacy|personal data|data broker|automated decision|autonomous vehicle|chatbot"),
    ("X", r"\bpets?\b|\bdogs?\b|\bcats?\b|animal|veterinar"),
    ("T", r"\btax|budget|expenditure limit|levy rate"),
    ("E", r"school|student|education|teacher|college|universit|tuition"),
    ("K", r"child|foster|famil|developmental disabilit|juvenile dependency"),
    ("O", r"housing|landlord|tenant|homeless|dwelling|zoning|land use|mortgage"),
    ("L", r"worker|wage|employ|retirement|pension|labor|industrial insurance|occupational"),
    ("H", r"health|medic|hospital|patient|pharmac|drug|nurs|dental|opioid|abortion"),
    ("R", r"transportation|highway|vehicle|ferr(y|ies)|toll|traffic|transit|driver"),
    ("V", r"environment|energy|climate|water|wildlife|fish|forest|recycl|pollut|utilit|electric|farm|agricultur|salmon"),
    ("J", r"crim|court|police|law enforcement|offen[sd]|sentenc|correction|jail|victim|fire protection|emergency"),
    ("C", r"business|consumer|insurance|licens|liquor|alcohol|cannabis|gambling|contract"),
]


def local(el, name):
    for c in el.iter():
        if c.tag.rsplit("}", 1)[-1] == name and not len(c):
            return (c.text or "").strip()
    return ""


def call(path, **params):
    req = urllib.request.Request(
        BASE + path + "?" + urllib.parse.urlencode(params),
        headers={"User-Agent": "wa-bill-tracker (github.com/stubberquist)"})
    with urllib.request.urlopen(req, timeout=90) as r:
        return list(ET.fromstring(r.read()))


def topic(text):
    return next((k for k, rx in RULES if re.search(rx, text, re.I)), "N")


def build(records, members, topics, old, today):
    party = {local(m, "Id"): local(m, "Party") for m in members}
    found = {}
    for r in records:
        kind = next((c.text.strip() for c in r.iter()
                     if c.tag.rsplit("}", 1)[-1] == "ShortLegislationType" and not len(c)), "")
        if kind not in KINDS:
            continue
        bid = f'{local(r, "OriginalAgency")[:1]}{kind} {local(r, "BillNumber")}'
        title, short = local(r, "LongDescription"), local(r, "ShortDescription")
        if re.search(r"testing bill", title + short, re.I):
            continue
        ver = int(local(r, "SubstituteVersion") or 0) * 10 + int(local(r, "EngrossedVersion") or 0)
        if bid in found and found[bid][0] >= ver:
            continue
        dates = [local(r, "IntroducedDate")[:10], local(r, "ActionDate")[:10]]
        filed = old.get(bid, {}).get("filed") or next((d for d in dates if d > "2000"), today)
        found[bid] = (ver, {
            "id": bid, "name": short, "title": title, "filed": filed,
            "sponsor": local(r, "Sponsor").strip("()"),
            "party": party.get(local(r, "PrimeSponsorID"), ""),
            "status": local(r, "HistoryLine"),
            "topic": topics.get(bid) or topic(title + " " + short)})
    return sorted((b for _, b in found.values()),
                  key=lambda b: (b["id"].split()[0], int(b["id"].split()[1])))


def read_old():
    try:
        s = open(OUT, encoding="utf-8").read()
        return json.loads(s[s.index("["):s.rindex("]") + 1])
    except (OSError, ValueError):
        return []


def main():
    now = datetime.datetime.now(ZoneInfo("America/Los_Angeles"))
    old = read_old()
    records = call("LegislationService.asmx/GetPrefiledLegislation")
    try:  # bills leave the prefiled list once the session opens
        records += call("LegislationService.asmx/GetLegislationIntroducedSince", sinceDate=SINCE)
    except Exception as e:
        if now.date() >= datetime.date(2027, 1, 11):
            raise
        print("Introduced list unavailable before session:", e)
    members = call("SponsorService.asmx/GetSponsors", biennium=BIENNIUM)
    bills = build(records, members, json.load(open(TOPICS)),
                  {b["id"]: b for b in old}, now.date().isoformat())
    if not bills or len(bills) < len(old) * 0.8:
        sys.exit(f"Refusing to replace {len(old)} bills with {len(bills)}")
    if bills == old:
        print("No changes,", len(bills), "bills")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f'window.UPDATED={json.dumps(now.isoformat(timespec="minutes"))};\nwindow.BILLS=[\n'
                + ",\n".join(json.dumps(b, ensure_ascii=False) for b in bills) + "\n];\n")
    print(f"Wrote {len(bills)} bills ({len(bills) - len(old):+d})")


if __name__ == "__main__":
    main()
