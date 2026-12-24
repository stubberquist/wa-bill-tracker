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
PICKS = os.path.join(ROOT, "scripts", "picks.json")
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


def stage(origin, status, line, prev=1):
    """Furthest step reached: 1 filed, 2 committee, 3 floor, 4 second chamber,
    5 passed both, 6 law. Never moves backward, because bills are often returned
    to their first chamber late in the process."""
    s, both = status.strip(), f"{status} {line}"
    if re.match(r"C \d+ L", s) or re.search(r"effective date|^chapter \d+", line, re.I):
        n = 6
    # Only "Gov vetoed" or "Ret to Gov" mean the governor. "S Loc Gov" and
    # "S State Gov/Trib" are committees.
    elif re.search(r"^gov\b|\bto gov\b", s, re.I) \
            or re.search(r"governor|filed sec|secretary of state|(speaker|president) signed|passed (legis|final passage)", both, re.I) \
            and "referred to" not in line.lower():
        n = 5
    elif re.search(r"third reading, (passed|adopted)|passed 3rd|concur|insists|recede", both, re.I):
        n = 4 if s[:1] == origin or re.search(r"concur|insists|recede", both, re.I) else 5
    elif s[:1] in "HS" and s[:1] and s[:1] != origin and "refiled" not in s:
        n = 4
    elif re.search(r"\brules\b|reading$|amended|adopted", s, re.I):
        n = 3
    elif not s or "refiled" in s:
        n = 1
    else:
        n = 2
    return max(n, prev)


def note(status, line, veto):
    if veto:
        return "Vetoed"
    return "Set aside" if re.search(r"rules x", status, re.I) else ""


def sponsor(text):
    """The name in brackets: (Goodman), or APP(Goodman) on a committee's substitute."""
    m = re.search(r"\((.*)\)\s*$", text)
    return (m[1] if m else text).strip()


def topic(text):
    return next((k for k, rx in RULES if re.search(rx, text, re.I)), "N")


def reasons(kind, title, governor):
    """Why a bill counts as significant by itself. Hand-picked bills are in picks.json."""
    why = []
    if kind == "JR":  # Washington uses joint resolutions to amend its constitution
        why.append("Would change the state constitution")
    if governor:
        why.append("Requested by the governor")
    if re.search(r"(biennium|supplemental|operating|capital|transportation)\b.*\bappropriations\b"
                 r"|transportation appropriations for|\b(operating|capital|transportation) budget\.?$", title, re.I):
        why.append("State budget")
    return why


def build(records, members, topics, picks, old, today):
    party = {local(m, "Id"): local(m, "Party") for m in members}
    found = {}
    for r in records:
        if local(r, "Biennium") not in ("", BIENNIUM):
            continue
        kind = next((c.text.strip() for c in r.iter()
                     if c.tag.rsplit("}", 1)[-1] == "ShortLegislationType" and not len(c)), "")
        if kind not in KINDS:
            continue
        bid = f'{local(r, "OriginalAgency")[:1]}{kind} {local(r, "BillNumber")}'
        title, short = local(r, "LongDescription"), local(r, "ShortDescription")
        if re.search(r"testing bill", title + short, re.I):
            continue
        status, line = local(r, "Status"), local(r, "HistoryLine")
        # Each substitute has its own record; skip those that were replaced or rejected.
        live = not re.search(r"\bsubst\b", status)
        ver = 1000 * live + int(local(r, "SubstituteVersion") or 0) * 10 + int(local(r, "EngrossedVersion") or 0)
        if bid in found and found[bid][0] >= ver:
            continue
        dates = [local(r, "IntroducedDate")[:10], local(r, "ActionDate")[:10]]
        was = old.get(bid, {})
        n = stage(bid[0], status, line, was.get("stage", 1))
        moves = list(was.get("moves", []))
        acted = dates[1] if dates[1] > "2000" else today
        if line and (not moves or moves[-1][1] != line):
            moves.append([acted, line])
        filed = old.get(bid, {}).get("filed") or next((d for d in dates if d > "2000"), today)
        found[bid] = (ver, {
            "id": bid, "name": short, "title": title, "filed": filed,
            "sponsor": sponsor(local(r, "Sponsor")),
            "party": party.get(local(r, "PrimeSponsorID"), ""),
            "stage": n, "note": note(status, line, local(r, "Veto") == "true"),
            "moved": moves[-1][0] if moves else filed, "moves": moves,
            "topic": topics.get(bid) or topic(title + " " + short),
            "why": reasons(kind, title, local(r, "RequestedByGovernor") == "true"),
            "pick": picks.get(bid, "")})
    bills = [b for _, b in found.values()]
    # A bill with no hand-set topic or pick takes the one set for its twin in the other chamber.
    twins = {b["title"]: topics[b["id"]] for b in bills if b["id"] in topics}
    picked = {b["title"]: b["pick"] for b in bills if b["pick"]}
    for b in bills:
        b["pick"] = b["pick"] or picked.get(b["title"], "")
        if b["id"] not in topics:
            b["topic"] = twins.get(b["title"], b["topic"])
    return sorted(bills,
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
        # Introduced first: on a tie build() keeps the first record, and a prefiled copy may be stale.
        records = call("LegislationService.asmx/GetLegislationIntroducedSince", sinceDate=SINCE) + records
    except Exception as e:
        if now.date() >= datetime.date(2027, 1, 11):
            raise
        print("Introduced list unavailable before session:", e)
    members = call("SponsorService.asmx/GetSponsors", biennium=BIENNIUM)
    bills = build(records, members, json.load(open(TOPICS)), json.load(open(PICKS)),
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
