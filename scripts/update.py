#!/usr/bin/env python3
"""Refresh site/bills.js from the Washington Legislature's public web services.

Standard library only. If the service fails or returns far fewer bills than
before, the script exits with an error and leaves the existing data alone.
"""
import concurrent.futures, datetime, json, os, re, sys, urllib.parse, urllib.request
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import record, score

BASE = "https://wslwebservices.leg.wa.gov/"
BIENNIUM, SINCE = "2027-28", "2026-12-01"
ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
OUT = os.path.join(ROOT, "site", "bills.js")
RULES_OUT = os.path.join(ROOT, "site", "rules.js")  # the formula the page shows, from the tables in score.py
TOPICS = os.path.join(ROOT, "scripts", "topics.json")
NOTES = os.path.join(ROOT, "scripts", "notes.json")
FACTS = os.path.join(ROOT, "scripts", "facts.json")  # what was learned about each bill, so it is asked for only once
FEEDS = {  # Washington news feeds that carry whole stories, so bill numbers can be found in them
    "Washington State Standard": "https://washingtonstatestandard.com/feed/",
    "OPB": "https://www.opb.org/arc/outboundfeeds/rss/?outputType=xml",
    "MyNorthwest": "https://mynorthwest.com/feed/",
    "The Columbian": "https://www.columbian.com/feed/",
    "Lynnwood Times": "https://lynnwoodtimes.com/feed/",
    "The Urbanist": "https://www.theurbanist.org/feed/",
    "Cascade PBS": "https://www.cascadepbs.org/feed",
}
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


def fetch(url, timeout=90):
    req = urllib.request.Request(url, headers={"User-Agent": "wa-bill-tracker (github.com/stubberquist)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def call(path, **params):
    return list(ET.fromstring(fetch(BASE + path + "?" + urllib.parse.urlencode(params))))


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


def signals(kind, title, record):
    """Points for what kind of bill it is, from the Legislature's own record."""
    out = []
    if re.search(r"(biennium|supplemental|operating|capital|transportation)\b.*\bappropriations\b"
                 r"|transportation appropriations for|\b(operating|capital|transportation) budget\.?$", title, re.I):
        out.append(score.SIGNALS["budget"])
    if kind == "JR":  # Washington uses joint resolutions to amend its constitution
        out.append(score.SIGNALS["constitution"])
    if local(record, "RequestedByGovernor") == "true":
        out.append(score.SIGNALS["governor"])
    elif "true" in (local(record, "RequestedByDepartment"), local(record, "RequestedByOther")):
        out.append(score.SIGNALS["agency"])
    return out


def doc_name(number, sub, eng):
    """The Legislature's file name for a version: 1001, 1001-S, 1001-S2.E."""
    n = lambda v: str(v) if v > 1 else ""
    return number + (f"-S{n(sub)}" if sub else "") + (f".E{n(eng)}" if eng else "")


def build(records, members, topics, notes, old, today):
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
        sub, eng = int(local(r, "SubstituteVersion") or 0), int(local(r, "EngrossedVersion") or 0)
        ver = 1000 * live + sub * 10 + eng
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
            "doc": doc_name(local(r, "BillNumber"), sub, eng), "status": status,
            "signals": signals(kind, title, r),
            # A note describes the bill as filed, so it goes once the bill is rewritten.
            "plain": notes.get(bid, "") if not sub and not eng else "",
            "news": was.get("news", [])})
    bills = [b for _, b in found.values()]
    # A bill with no hand-set topic takes the one set for its twin in the other chamber.
    twins = {b["title"]: topics[b["id"]] for b in bills if b["id"] in topics}
    plain = {b["title"]: b["plain"] for b in bills if b["plain"]}
    for b in bills:
        if "-S" not in b["doc"] and ".E" not in b["doc"]:
            b["plain"] = b["plain"] or plain.get(b["title"], "")
        if b["id"] not in topics:
            b["topic"] = twins.get(b["title"], b["topic"])
    return sorted(bills,
                  key=lambda b: (b["id"].split()[0], int(b["id"].split()[1])))


def attempt(what, fn, *args, **kw):
    """Run one optional lookup. If it fails, say so and carry on; the next run tries again."""
    try:
        return fn(*args, **kw)
    except Exception as e:
        print(f"Skipped {what}: {e!r}"[:200])


def update_facts(bills, facts, members, today):
    """Look up what the score needs, only for bills that are new or have changed."""
    known, party = facts.setdefault("bills", {}), {local(m, "Id"): local(m, "Party") for m in members}
    if facts.get("version") != score.TEXT_VERSION:
        for f in known.values():
            f.pop("text", None)
        facts["version"] = score.TEXT_VERSION
    docs = {}
    for d in attempt("the list of bill texts", call, "LegislativeDocumentService.asmx/GetAllDocumentsByClass",
                     biennium=BIENNIUM, documentClass="Bills") or []:
        docs[local(d, "Name")] = (local(d, "HtmUrl"), local(d, "HtmLastModifiedDate"))

    def look(b):
        f = known.setdefault(b["id"], {})
        url, changed = docs.get(b["doc"], ("", ""))
        if url and f.get("text") != b["doc"] + " " + changed:
            url = url.replace("http:", "https:").replace("/Htm/", "/Xml/").replace(".htm", ".xml").replace(" ", "%20")
            got = attempt(f'text of {b["doc"]}', lambda: score.read_text(fetch(url)))
            who = attempt(f'sponsors of {b["id"]}', call, "LegislationService.asmx/GetSponsors", biennium=BIENNIUM, billId=b["id"])
            if got and who is not None:
                f.update(got, text=b["doc"] + " " + changed, sponsors=len(who),
                         both={"D", "R"} <= {party.get(local(p, "Id")) for p in who})
        if b["stage"] >= 4 and f.get("voted") != b["stage"]:
            votes = attempt(f'votes on {b["id"]}', call, "LegislationService.asmx/GetRollCalls", biennium=BIENNIUM, billNumber=b["id"].split()[1])
            if votes is not None:
                f.update(voted=b["stage"], against=closest(votes))

    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        list(pool.map(look, bills))
    # Each committee meeting is read once, after it was held.
    done, day = set(facts.get("meetings", [])), datetime.date.fromisoformat(today)
    ids = {b["id"].split()[1]: b["id"] for b in bills}
    for m in attempt("committee meetings", call, "CommitteeMeetingService.asmx/GetCommitteeMeetings",
                     beginDate=(day - datetime.timedelta(7)).isoformat(), endDate=today) or []:
        agenda = local(m, "AgendaId")
        if agenda in done or local(m, "Cancelled") == "true" or local(m, "Date")[:10] >= today:
            continue
        items = attempt(f"meeting {agenda}", call, "CommitteeMeetingService.asmx/GetCommitteeMeetingItems", agendaId=agenda)
        if items is None:
            continue
        done.add(agenda)
        for i in items:
            bill = ids.get(re.sub(r"\D", "", local(i, "BillId")))
            if bill and "public" in (local(i, "HearingType") + local(i, "HearingTypeDescription")[:20]).lower():
                known[bill]["heard"] = True
    facts["meetings"] = sorted(done)


def closest(votes):
    """The largest share voting no in a final passage vote, from 0 to 1."""
    shares = [0.0]
    for v in votes:
        if re.search(r"final passage", local(v, "Motion"), re.I):
            yes, no = (int(next((local(c, "Count") for c in v if c.tag.endswith(k)), "") or 0) for k in ("YeaVotes", "NayVotes"))
            shares.append(no / ((yes + no) or 1))
    return round(max(shares), 2)


def update_news(bills):
    for outlet, url in FEEDS.items():
        found = attempt(f"news from {outlet}", lambda: score.find_news(outlet, fetch(url, 30), bills)) or {}
        for b in bills:
            seen = {s["url"] for s in b["news"]}
            b["news"] = sorted(b["news"] + [s for s in found.get(b["id"], []) if s["url"] not in seen], key=lambda s: s["date"])


def read_json(path, empty):
    try:
        return json.load(open(path, encoding="utf-8"))
    except (OSError, ValueError):
        return empty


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
    bills = build(records, members, json.load(open(TOPICS)), json.load(open(NOTES)),
                  {b["id"]: b for b in old}, now.date().isoformat())
    if not bills or len(bills) < len(old) * 0.8:
        sys.exit(f"Refusing to replace {len(old)} bills with {len(bills)}")
    facts = read_json(FACTS, {})
    update_facts(bills, facts, members, now.date().isoformat())
    update_news(bills)
    signals = attempt("the facts for the session record", record.before, bills)
    score.score(bills, facts["bills"])
    attempt("the session record", record.save, bills, facts["bills"], signals, FEEDS, now,
            os.path.join(record.DIR, BIENNIUM))
    for b in bills:
        del b["doc"], b["status"]
    with open(FACTS, "w", encoding="utf-8") as f:
        rows = ",\n".join(f"{json.dumps(k)}: {json.dumps(v, sort_keys=True)}" for k, v in sorted(facts["bills"].items()))
        f.write(f'{{"version": {facts["version"]}, "meetings": {json.dumps(facts["meetings"])}, "bills": {{\n{rows}\n}}}}\n')
    with open(RULES_OUT, "w", encoding="utf-8") as f:
        f.write(f"window.RULES={json.dumps({**score.rules(), 'feeds': list(FEEDS)}, ensure_ascii=False)};\n")
    if bills == old:
        print("No changes,", len(bills), "bills")
        return
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(f'window.UPDATED={json.dumps(now.isoformat(timespec="minutes"))};\nwindow.BILLS=[\n'
                + ",\n".join(json.dumps(b, ensure_ascii=False) for b in bills) + "\n];\n")
    print(f"Wrote {len(bills)} bills ({len(bills) - len(old):+d})")


if __name__ == "__main__":
    main()
