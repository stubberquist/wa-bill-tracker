"""Score every bill from 0 to 100 on how much it would change and how much is happening with it.

Four parts, added up:
  Reach     up to 50  how many people the subject touches, how much law changes, how strong the legal effect is
  News      up to 20  stories in Washington news feeds that name the bill
  Support   up to 10  sponsors, both parties, a matching bill in the other chamber
  Progress  up to 20  hearings, votes and passage

The score never looks at which party leads a bill or whether a change goes up or down, only at its size.
update.py collects the facts and calls score(). To change the scoring, edit the tables here.
"""
import datetime, email.utils, html, math, re
import xml.etree.ElementTree as ET

TEXT_VERSION = 1  # raise this when read_text() changes, so every bill's text is read again
MAX = {"Reach": 50, "News": 20, "Support": 10, "Progress": 20}

# Subjects by how many people they touch. Highest match wins. Each is (points, label, pattern).
# The pattern is tried on the bill's title; TEXT_SUBJECTS are also looked for in the bill's own changes.
SUBJECTS = [
    (24, "voting and elections", r"\bballots?\b|voter (eligib|regist)|voting rights|ranked.choice|\belections?/|election (integrity|day)|vote.by.mail|term limits|campaign contribution|political spending"),
    (24, "guns", r"firearm|assault weapon|bear arms|ammunition"),
    (24, "abortion", r"abortion|reproductive"),
    (24, "immigration enforcement", r"immigration (enforce|agent)|immigrant"),
    (24, "clock changes", r"standard time|daylight saving"),
    (24, "major state taxes", r"\bincome tax|millionaire|wealth tax|capital gains|excise taxes|property tax(es)? ?(relief|limit|increase|rate|levy|/)|property/tax"
                              r"|levy lid|taxable value|gas tax|fuel tax rate|sales (and use )?tax (rate|increase|reduction)|(road|mileage|per.mile) (usage )?(charge|fee)"
                              r"|business and occupation tax$|transportation resources"),
    (24, "overall state spending", r"expenditure limit|spending limit|budget(ing)? process|(operating|capital|transportation) budget|appropriations for"),
    (24, "energy bills", r"utility rates|(electric|gas) (rates|bills)|energy (efficiency and )?affordab"),
    (24, "rent and evictions", r"\brent(al)? (increase|cap|stabili)|landlord.tenant|eviction|residential tenan"),
    (24, "pay and leave for most workers", r"minimum wage|paid (sick|family)|overtime|noncompet"),
    (24, "driving", r"impaired driving|driver.?s.? licens|speed limit|\btolls\b|tolling|car tabs?|vehicle (license|registration) fee"),
    (24, "personal data and online safety", r"(personal|consumer) data|data (privacy|broker)|chatbot|social media"),
    (24, "public schools statewide", r"school funding|basic education fund|phone.free|scholarship granting|educational savings"
                                     r"|graduation requirement|school levies|public education system"),
    (14, "police and sentencing", r"death penalty|law enforcement (use|account)|use of force|sentencing|\bfelony\b|\bcrimes?\b|public defen[sd]"),
    (14, "health coverage and costs", r"health (insurance|coverage|plan)|primary care|drug pric|medicaid|health care (access|costs)"),
    (14, "homelessness and housing", r"homeless|unlawful camping|housing|mobile home|\btenants?\b|dwelling|zoning|residential zones"),
    (14, "energy and climate", r"clean energy|climate|fossil fuel|data center|carbon|nuclear|electric(al)? grid"),
    (14, "everyday purchases", r"beverage container|retail bags|bags provided|subscription|gift card|consumer prod|plastic|tobacco|vapor product|alcohol"),
    (14, "workers", r"\bworkers?\b|\bemployers\b|unemployment|\bwages\b|collective bargaining|workplace"),
    (14, "artificial intelligence", r"artificial intelligence|automated decision|\bAI\b"),
    (14, "children and families", r"child care|foster|parental rights|families with children"),
    (14, "schools and colleges", r"schools?\b|students?\b|college|higher education|postsecondary|teacher"),
    (14, "roads and transit", r"transportation|transit|traffic|highway|ferr(y|ies)|high occupancy"),
    (14, "home insurance", r"wildfire risk|nonrenewal|benefits in property insurance"),
    (7, "health care", r"health|hospital|patient|medic|nurs(e|ing)|dent(al|ist)|mammogram"),
    (7, "public safety", r"law enforcement|police|criminal|offender|corrections|juvenile|sex offen|predator|arson|roadway|fire protection|emergenc"),
    (7, "energy", r"energy"),
    (7, "education", r"education|learning"),
    (7, "local government", r"\bcit(y|ies)\b|count(y|ies)|local government|annexation"),
    (7, "the environment", r"water|wildlife|fish|forest|hazardous|toxic|pesticide|herbicide|environment"),
    (7, "taxes on some people or businesses", r"\btax(es|ation)?\b"),
    (7, "consumers and businesses", r"insurance|consumer|business|licens"),
]
TEXT_SUBJECTS = [  # (points, label, pattern, least mentions in the bill's own changes)
    (24, "abortion", r"\babortions?\b", 3),
    (24, "immigration enforcement", r"immigration (enforcement|authorit|agent|officer|official|detention|and customs)|civil immigration|deport(ed|ation)", 3),
    (24, "driving", r"driving under the influence|alcohol concentration", 2),
]
# A bill mostly about one group, program or clean-up reaches fewer people than its subject suggests.
NARROW = (r"\bpilot\b|grant program|\bexempt|preference|retire(e|ment)|pension|COLA|cost-of-living|LEOFF|\bPERS\b"
          r"|advisory|certif(ied|ication)|credential|licensure|compact\b|titles?\b|recommendations|administrative|technical|clarifying|modernizing language"
          r"|records?\b|report(ing)?\b|notifications?\b|definition|sunset|expiration|training|conservation district|trustees|on-base|armed forces|military|servicemember|veteran"
          r"|\baccount\b|state employees|school (board|director)|voter registration day|adaptive")
CEREMONIAL = (r"nickname|state (shark|sandstone|symbol|bird|flower|fruit|song)|\bmemorial\b(?!.*congress)|overpass|commemorat|celebrating|religious holidays"
              r"|orange shirt|designating the")
EFFECTS = [  # (points, label, pattern on the bill's own changes)
    (6, "sets or changes a tax", r"tax (is|are) (hereby )?(levied|imposed)|(levy|impose|levied|imposed) (and collect(ed)? )?(a|an|the|upon)\b.{0,80}\btax(es)?\b"),
    (4, "changes a crime or its penalty", r"is guilty of|class [abc] felony|gross misdemeanor|\bmisdemeanor\b"),
    (3, "allows fines", r"civil (penalt|infraction)"),
    (3, "allows lawsuits", r"civil action|cause of action"),
    (3, "overrides local rules", r"preempts?\b"),
]
ENDS = r"\b(prohibit|bann?ing|repeal|reinstat|eliminat|expiring|limiting|requiring washington)"  # in the title
STOP = set("concerning establishing providing relating washington state requiring regarding creating certain other program programs "
           "their under within through about based which these those including modifying improving expanding increasing addressing "
           "public services service people legislature senate house bills would".split())


def tag(e):
    return e.tag.rsplit("}", 1)[-1]


def words(s):
    return len(re.findall(r"[A-Za-z]{2,}", s))


def read_text(xml):
    """What a bill's text says it would change, as a small set of facts. Unchanged existing law is ignored."""
    root, new, gone = ET.fromstring(xml), [], []
    skip = {"RCWNoteSection", "History", "RevNote", "Caption", "AnnNote"}

    def walk(e, out):
        style = e.get("amendingStyle") or ""
        if tag(e) in skip or tag(e) == "BillSectionHeader" and out is None:
            return
        out = new if style.startswith("add") else gone if style.startswith("strike") else out
        if out is not None:
            out.append(e.text or "")
        for c in e:
            walk(c, out)
            if out is not None:
                out.append(c.tail or "")

    repealed = 0
    for s in root.iter():
        if tag(s) == "BillSection":
            repealed += sum(tag(x) == "RepealNumber" for x in s.iter())
            walk(s, new if s.get("type") == "new" else None)
    text = re.sub(r"\s+", " ", " ".join(new + gone)).lower()
    return {"words": words(text), "repealed": repealed,
            "effects": [n for n, (_, _, rx) in enumerate(EFFECTS) if re.search(rx, text)],
            "subjects": [n for n, (_, _, rx, least) in enumerate(TEXT_SUBJECTS) if len(re.findall(rx, text)) >= least]}


def reach(bill, facts):
    parts, name = [], f'{bill["name"]} | {bill["title"]}'
    if re.search(CEREMONIAL, name, re.I):
        return [[2, "Symbolic or ceremonial"]]
    hits = [(p, l) for p, l, rx in SUBJECTS if re.search(rx, name, re.I)]
    text = [(p, l) for n, (p, l, _, _) in enumerate(TEXT_SUBJECTS) if n in facts.get("subjects", [])]
    if hits or text:
        points, label = max(hits + text, key=lambda x: x[0])
        # Ending a tax break or a ban reaches further than adding an exception to one.
        narrow = re.search(NARROW, name, re.I) and not re.search(ENDS, bill["title"], re.I) and not (text and points == 24)
        tiny = "words" in facts and facts["words"] < 100 and not facts["repealed"] and not bill["signals"] and not re.search(ENDS, bill["title"], re.I)
        if narrow or tiny:
            parts.append([points // 2, f"Narrow change on {label}"])
        else:
            parts.append([points, f"Touches {label}"])
    size = facts.get("words", 0) + 300 * facts.get("repealed", 0)
    if size >= 150:
        n = facts["repealed"]
        does = [f'Changes about {round(facts["words"], -2 if facts["words"] > 250 else -1):,} words of law'] * (facts["words"] >= 50)
        does += [f'{"r" if does else "R"}epeals {n} section{"s" * (n > 1)}{"" if does else " of law"}'] * (n > 0)
        parts.append([min(10, round(5 * math.log10(size / 100))), " and ".join(does)])
    force = [[p, l] for p, l in bill["signals"]]
    force += [[EFFECTS[n][0], EFFECTS[n][1].capitalize()] for n in facts.get("effects", [])]
    if re.search(ENDS, bill["title"], re.I):
        force.append([5, "Bans, ends, limits or brings back something"])
    return parts + cap(force, 16)


def cap(parts, limit):
    """Keep parts in order until their points reach the limit."""
    out, left = [], limit
    for p, label in sorted(parts, key=lambda x: -x[0]):
        if left > 0:
            out.append([min(p, left), label])
            left -= min(p, left)
    return out


def news_points(stories):
    # A story that lists five or more bills says less about each one, so it counts half.
    weight = sum(0.5 if s["bills"] >= 5 else 1 for s in stories)
    return min(20, round(8 * min(weight, 1) + 4 * max(weight - 1, 0)))


def support(facts, twin):
    out, n = [], facts.get("sponsors", 0)
    if n >= 5:
        out.append([5 if n >= 20 else 4 if n >= 10 else 2, f"{n} sponsors"])
    if facts.get("both"):
        out.append([2, "Sponsors from both parties"])
    if twin:
        out.append([3, f"Matching bill in the other chamber ({twin})"])
    return out


def progress(bill, facts):
    out = []
    step = {3: (6, "Out of committee"), 4: (10, "Passed one chamber"), 5: (14, "Passed both chambers"), 6: (16, "Became law")}.get(bill["stage"])
    if step:
        out.append(list(step))
    elif facts.get("heard"):
        out.append([3, "Had a public hearing"])
    if facts.get("against", 0) >= 0.35:
        out.append([4, "Close floor vote"])
    return out


def score(bills, facts):
    """Add score and parts to each bill. Matching bills share facts about text, sponsors and news."""
    by, merged = {}, {}
    for b in bills:
        by.setdefault(b["title"], []).append(b)
    for b in bills:
        f = facts.get(b["id"], {})
        twin = next((x for x in by[b["title"]] if x["id"][0] != b["id"][0]), None)
        news = {s["url"]: s for x in (b, twin) if x for s in x["news"]}
        fs = dict(f)
        if twin:  # Senate bills list only their lead sponsor until the session opens
            g = facts.get(twin["id"], {})
            fs["sponsors"] = max(f.get("sponsors", 0), g.get("sponsors", 0))
            fs["both"] = f.get("both") or g.get("both")
        groups = {"Reach": reach(b, f if f.get("words") or not twin else facts.get(twin["id"], {})),
                  "News": [[news_points(news.values()), f'{len(news)} news stor{"y" if len(news) == 1 else "ies"}']] if news else [],
                  "Support": support(fs, twin and twin["id"]), "Progress": progress(b, f)}
        b["parts"] = [[k, p, label] for k, v in groups.items() for p, label in v]
        b["score"] = sum(min(MAX[k], sum(p for p, _ in v)) for k, v in groups.items())
        merged[b["id"]] = sorted(news.values(), key=lambda s: s["date"])
    for b in bills:
        b["news"] = merged[b["id"]]
        del b["signals"]  # now part of the score
    return bills


def key_words(bill):
    return {w[:6] for w in re.findall(r"[a-z]{5,}", f'{bill["name"]} {bill["title"]}'.lower()) if w not in STOP}


def find_news(outlet, xml, bills, years=("2027", "2028")):
    """Stories in a feed that name a bill: {bill id: [story]}. Bill numbers repeat every two years, so a mention
    counts only with a link to this session's bill, or with words from the bill's title close by."""
    byid, found = {(b["id"][0], b["id"].split()[1]): b for b in bills}, {}
    for item in ET.fromstring(xml).iter("item"):
        get = lambda n: item.findtext(n) or ""
        url, title = get("link").strip(), html.unescape(get("title")).strip()
        try:
            day = email.utils.parsedate_to_datetime(get("pubDate")).date().isoformat()
        except (TypeError, ValueError):
            continue
        raw = get("{http://purl.org/rss/1.0/modules/content/}encoded") or get("description")
        links = {}
        for a in re.findall(r'href="([^"]*leg\.wa\.gov[^"]*)"', raw):
            m, y = re.search(r"BillNumber=(\d{4})", html.unescape(a), re.I), re.search(r"Year=(\d{4})", a, re.I)
            if m:
                links.setdefault(m[1], set()).add(y[1] if y else "")
        text = title + ". " + html.unescape(re.sub(r"<[^>]+>", " ", raw))
        spots = {}
        for m in re.finditer(r"\b(?:(House|Senate) (?:Joint (?:Resolution|Memorial) |Bill )|([HS])(?:B|JR|JM)\s?)(\d{4})\b", text):
            spots.setdefault(((m[1] or m[2])[0], m[3]), []).append(m.start())
        for n, ys in links.items():
            spots.setdefault(("H" if int(n) < 5000 else "S", n), [])
        hits = []
        for (ch, n), places in spots.items():
            b = byid.get((ch, n))
            if not b or day < b["filed"]:
                continue
            ys = links.get(n, set()) - {""}
            near = " ".join(text[max(0, p - 400):p + 400] for p in places).lower()
            stems = {w[:6] for w in re.findall(r"[a-z]{5,}", near)}
            if ys & set(years) or not ys and len(key_words(b) & stems) >= min(2, len(key_words(b))):
                hits.append(b["id"])
        if hits and url.startswith("https://"):
            for h in hits:
                found.setdefault(h, []).append({"date": day, "outlet": outlet, "title": title, "url": url, "bills": len(hits)})
    return found
