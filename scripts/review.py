"""Compare the scores bills had early in the session with what then happened to them.

  python3 scripts/review.py           write site/review.html and site/review.csv from history/
  python3 scripts/review.py --daily   the same, but at most once a day (the update job uses this)

To try other point values, edit the tables in score.py and run this again: the page then shows the edited scoring beside
the published one, worked out from the facts recorded at the time. New keywords for a bill's title can be tried the same
way. New patterns for a bill's text can't, because the texts themselves are not kept.
"""
import argparse, collections, csv, datetime, html, io, os, re

import record, score

SESSIONS = {  # year: (first day of filing, opening day, last day of the regular session, day the review stops counting)
    2027: ("2026-12-01", "2027-01-11", "2027-04-25", "2027-12-01"),
}
SITE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "site")
SETTLE = 7  # a bill's early score is taken this many days after it was filed, or after opening day if that is later
FEW = 20  # with fewer bills than this, a share says little
GROUPS = ["Top 5%", "Next 15%", "Next 30%", "Bottom half"]
RESULTS = [("news", "Later news"), ("heard", "Had a hearing"), ("passed", "Passed a chamber"), ("law", "Became law")]


def day_after(day, n):
    return (datetime.date.fromisoformat(day) + datetime.timedelta(n)).isoformat()


def early_part(parts, limits):
    """Points by group without Progress, which only says that a bill has already moved."""
    return {g: min(top, sum(p for k, p, _ in parts if k == g)) for g, top in limits.items() if g != "Progress"}


def load(session, folder):
    """Each bill's state when its early score was taken, and how it ended up."""
    start, opens, _, until = session
    now, early, formulas, formula, limits, last = {}, {}, [], None, {}, ""
    due = {}  # bill: the last day that still counts toward its early score
    titles = collections.defaultdict(set)

    def take(day):
        """Keep the early state of every bill whose last counting day is before this one."""
        for i in now.keys() - early.keys():
            if due[i] < day:  # with the matching bill as it stood, because the two share points
                early[i] = {**now[i], "twins": [dict(now[j]) for j in sorted(titles[now[i]["title"]])
                                                if j[0] != i[0] and now[j]["title"] == now[i]["title"] and not now[j]["gone"]]}

    for x in record.lines(folder):
        if x["t"][:10] >= until:
            break
        if x["t"][:10] != last[:10]:
            take(x["t"][:10])
        last = x["t"]
        if "formula" in x:
            formula, limits = x["formula"], x["rules"]["max"]
            formulas.append((x["t"][:10], formula))
            continue
        i = x["id"]
        now.setdefault(i, {}).update(x, formula=formula, limits=limits)
        if "title" in x:
            titles[x["title"]].add(i)
        due.setdefault(i, day_after(max(opens, now[i]["filed"]), SETTLE))
    take(last[:10])
    keep = {i for i, b in now.items() if not b["gone"] and start <= b["filed"] < until}
    return {i: now[i] for i in keep}, {i: early[i] for i in keep if i in early}, due, formulas, last


def rescore(early):
    """The early scores again, from the recorded facts and the tables now in score.py."""
    names = {name: n for n, (_, name, _) in enumerate(score.EFFECTS)}
    topics = {name: n for n, (_, name, _, _) in enumerate(score.TEXT_SUBJECTS)}
    out = {}
    for i, b in early.items():
        group = [b, *b["twins"]]
        bills = [{"id": x["id"], "name": x["name"], "title": x["title"], "stage": 1,
                  "signals": [score.SIGNALS[k] for k in x["signals"] if k in score.SIGNALS],
                  "news": [dict(zip(("date", "outlet", "url", "bills"), s)) for s in x["news"]]} for x in group]
        facts = {x["id"]: {"repealed": x["repealed"], "sponsors": x["sponsors"], "both": x["both"],
                           "effects": [names[n] for n in x["effects"] if n in names],
                           "subjects": [topics[n] for n in x["subjects"] if n in topics],
                           **({} if x["words"] is None else {"words": x["words"]})} for x in group}
        out[i] = [p[:3] for p in score.score(bills, facts)[0]["parts"]]
    return out


def results(b, taken):
    later = {s[2]: s for s in b["news"] if s[0] > taken}
    stories = sum(0.5 if s[3] >= score.NEWS["crowd"] else 1 for s in later.values())
    return {"heard": b["heard"] or b["stage"] >= 3, "passed": b["stage"] >= 4, "law": b["stage"] == 6 and b["note"] != "Vetoed",
            "stories": stories, "news": stories >= 1}


def pair_up(rows):
    """Matching House and Senate bills as one row, with the higher score and the better result, since only one of them needs to pass."""
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r["title"]].append(r)
    out = []
    for g in groups.values():
        g.sort(key=lambda r: -r["early"])
        far = max(g, key=lambda r: r["stage"])
        out.append({**g[0], "ids": [r["id"] for r in g], "again": max(r["again"] for r in g), "stories": max(r["stories"] for r in g),
                    "reached": far["reached"], **{k: any(r[k] for r in g) for k, _ in RESULTS}})
    return out


def right_way_round(rows, value, result):
    """Of all pairs of one bill with this result and one without, how often the one with it had the higher value. Ties count half."""
    yes, no = (collections.Counter(value(r) for r in rows if bool(r[result]) is w) for w in (True, False))
    pairs, good, below = sum(yes.values()) * sum(no.values()), 0, 0
    for v in sorted(yes.keys() | no.keys()):
        good += yes[v] * (below + no[v] / 2)
        below += no[v]
    return good / pairs if pairs else None


def rule(group, points, label):
    """One name for each rule, whatever numbers or bill it mentions."""
    if label.startswith("Narrow change on"):
        return "Narrow change, points halved"
    if label.startswith(("Changes about", "Repeals")):
        return "Large change, about 800 words or more" if points >= 5 else "Mid-size change, 150 to 800 words"
    if label.startswith("Matching bill"):
        return "Matching bill in the other chamber"
    if group == "News":
        return "In the news early"
    m = re.match(r"(\d+) sponsors$", label)
    return f"{next(k for k, p in score.SPONSORS if int(m[1]) >= k)} or more sponsors" if m and int(m[1]) >= score.SPONSORS[-1][0] else label


def table(head, rows, cls=""):
    cell = lambda c, tag, n: f'<{tag}{" class=n" if n else ""}>{c}</{tag}>'
    return (f'<div class="x"><table class="{cls}"><tr>{"".join(cell(html.escape(h), "th", n > 0) for n, h in enumerate(head))}</tr>'
            + "".join("<tr>" + "".join(cell(c, "td", n > 0) for n, c in enumerate(r)) + "</tr>" for r in rows) + "</table></div>")


def share(rows, key):
    return f"{sum(bool(r[key]) for r in rows) / len(rows):.0%}" if rows else "–"


def bill_list(rows, value):
    link = lambda r: " / ".join(f'<a href="https://app.leg.wa.gov/billsummary/?BillNumber={i.split()[1]}&amp;Year={r["year"]}&amp;Initiative=false">{i}</a>' for i in r["ids"])
    return table(["Bill", "Early score", "Later stories", "Got to"],
                 [[f'{link(r)} {html.escape(r["name"] or r["title"])}', value(r), f'{r["stories"]:g}', r["reached"]] for r in rows])


STEPS = ["Filed", "In committee", "On the floor", "Second chamber", "Passed both", "Became law"]


def build(year, folder):
    now, early, due, formulas, last = load(SESSIONS[year], folder)
    again = rescore(early)
    rows = []
    for i, b in sorted(early.items()):
        g = early_part(b["parts"], b["limits"])
        rows.append({"id": i, "name": b["name"], "title": b["title"], "filed": b["filed"], "year": year, "groups": g, "early": sum(g.values()),
                     "again": sum(early_part(again[i], score.MAX).values()), "rules": {rule(*p) for p in b["parts"] if p[0] != "Progress"},
                     "final": now[i]["score"], "reached": now[i]["note"] or STEPS[now[i]["stage"] - 1], "stage": now[i]["stage"], "formula": b["formula"], **results(now[i], due[i])})
    return {"year": year, "rows": rows, "waiting": len(now) - len(rows), "formulas": formulas, "last": last}


def page(r):
    rows, year = pair_up(r["rows"]), r["year"]
    changed = any(x["early"] != x["again"] for x in r["rows"])  # score.py has been edited since these scores were published
    _, opens, ends, until = SESSIONS[year]
    nice = lambda d: datetime.date.fromisoformat(d).strftime("%B %-d, %Y")
    out = [f"<h1>How the scores {'are doing' if r['last'][:10] <= ends else 'did'} in {year}</h1>",
           f'<p>Compares the score each bill had early on with what happened to it afterward. Recorded through {nice(r["last"][:10])}. '
           f'{len(r["rows"]):,} bills compared' + (f', {r["waiting"]:,} still too new.' if r["waiting"] else ".") + "</p>",
           f"<p>The early score is the one a bill had {SETTLE} days after it was filed, or {SETTLE} days after the session opened if it was filed before. "
           "It leaves out Progress points, because those only say that a bill has already moved.</p>"]
    if not rows:
        out.append(f"<p><b>Nothing to compare yet.</b> The first results appear after {nice(day_after(opens, SETTLE))}. Until then the site records every change.</p>")
        return out
    if r["last"][:10] <= ends:
        out.append(f"<p><b>The session is still going</b>, so these shares will keep rising until it ends on {nice(ends)}.</p>")
    ways = [("Published score" if changed else "Score", lambda x: x["early"])]
    if changed:
        ways.append(("Score with the formula now in score.py", lambda x: x["again"]))
    out.append("<h2>Did higher scores mean more happened?</h2>")
    for name, value in ways:
        ranked = sorted(rows, key=lambda x: (-value(x), x["id"]))
        at = [0, *(round(len(rows) * s) for s in (0.05, 0.2, 0.5)), len(rows)]
        cuts = [ranked[a:b] for a, b in zip(at, at[1:])]
        out.append((f"<h3>{name}</h3>" if changed else "")
                   + table(["Bills by early score", "Bills", *(l for _, l in RESULTS)],
                           [[f"{g}<small>{value(c[-1])} to {value(c[0])} points</small>", len(c), *(share(c, k) for k, _ in RESULTS)] for g, c in zip(GROUPS, cuts) if c]
                           + [["<b>All bills</b>", len(rows), *(share(rows, k) for k, _ in RESULTS)]]))
    out += ["<h2>Which parts of the score helped?</h2>",
            "<p>Take one bill that got a result and one that didn't. How often did the one that got it have more points early on? "
            "50% is no better than a coin flip, and 100% is always right.</p>"]
    pct = lambda v: "–" if v is None else f"{v:.0%}"
    values = ways + [(g, lambda x, g=g: x["groups"].get(g, 0)) for g in score.MAX if g != "Progress"]
    out.append(table(["Points", *(l for _, l in RESULTS)], [[n, *(pct(right_way_round(rows, v, k)) for k, _ in RESULTS)] for n, v in values]))
    out += ["<h2>Which rules helped?</h2>",
            f"<p>For each rule, the share of bills with it that got each result. Compare with the first row. Rules met by fewer than {FEW} bills are left out, "
            "because a few bills can be chance.</p>"]
    names = collections.Counter(n for x in rows for n in x["rules"])
    line = lambda n, c: [n, len(c), *(share(c, k) for k, _ in RESULTS)]
    order = sorted((n for n, c in names.items() if c >= FEW), key=lambda n: -sum(x["news"] for x in rows if n in x["rules"]) / names[n])
    out.append(table(["Rule", "Bills", *(l for _, l in RESULTS)], [line("<b>All bills</b>", rows)] + [line(html.escape(n), [x for x in rows if n in x["rules"]]) for n in order]))
    middle = sorted(x["early"] for x in rows)[len(rows) // 2]
    missed = sorted((x for x in rows if x["early"] <= middle and x["news"]), key=lambda x: (-x["stories"], x["early"]))[:20]
    quiet = sorted((x for x in rows if not x["news"] and not x["passed"]), key=lambda x: -x["early"])[:20]
    out += ["<h2>Scored low, then made news</h2>", f"<p>Bills in the lower half by early score ({middle} or less) with the most stories afterward.</p>",
            bill_list(missed, lambda x: x["early"]) if missed else "<p>None so far.</p>",
            "<h2>Scored high, then nothing</h2>", "<p>The highest early scores among bills with no later story that never passed a chamber.</p>",
            bill_list(quiet, lambda x: x["early"]) if quiet else "<p>None so far.</p>",
            "<h2>What to keep in mind</h2><ul>"
            "<li>Passing isn't the same as mattering. Many small technical bills pass easily, so the news column says more about whether the score found the big ones.</li>"
            "<li>News means at least one story, in the feeds the site reads, that gives the bill's number. A story naming "
            f"{score.NEWS['crowd']} or more bills counts as half. Other coverage isn't counted.</li>"
            "<li>Matching House and Senate bills count as one, with the higher score and the better result of the two. The spreadsheet lists them separately. "
            "Two bills have two chances, so the “Matching bill” rule looks a little better here than it is.</li>"
            + (f"<li>A bill that doesn't pass in {year} can come back in {year + 1}. Movement from {nice(until)} on isn't counted here.</li>" if year % 2 else "")
            + "</ul>"]
    out.append("<p>Formulas used: " + ", ".join(f"{f} from {nice(d)}" for d, f in r["formulas"]) + ".</p>")
    return out


STYLE = """:root{color-scheme:light dark;--bg:light-dark(#fff,#0c1512);--ink:light-dark(#13211b,#e9f1ec);--mute:light-dark(#53635b,#a3b4ab);--line:light-dark(#d5ddd8,#2a3a33);--link:light-dark(#0d5a40,#7fd6b0)}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 Archivo,system-ui,sans-serif}
main{max-width:900px;margin:auto;padding:20px max(16px,3vw) 60px}h1{font-size:clamp(28px,5vw,42px);line-height:1.1;margin:12px 0}h2{font-size:22px;margin:36px 0 6px}h3{font-size:16px;margin:18px 0 4px}
p,li{max-width:72ch}a{color:var(--link)}.x{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:15px}th,td{text-align:left;padding:7px 10px 7px 0;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:13px;line-height:1.3;color:var(--mute);vertical-align:bottom}.n{text-align:right;font-variant-numeric:tabular-nums;padding:7px 0 7px 10px;min-width:62px}td:first-child{min-width:150px}td small{display:block;color:var(--mute)}
@media(max-width:620px){table{font-size:14px}th{font-size:12px}.n{padding-left:6px;min-width:46px}td:first-child{min-width:104px}}"""


def write(r, site=SITE):
    text = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{r["year"]} score review: Washington bill tracker</title><meta name="built" content="{datetime.date.today().isoformat()}">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Archivo:wght@400..800&display=swap"><style>{STYLE}</style></head>
<body><main><p><a href="./">Back to the bills</a></p>
{chr(10).join(page(r))}
{'<p><a href="review.csv">Every bill as a spreadsheet (CSV)</a></p>' if r["rows"] else ""}</main></body></html>
"""
    sheet = io.StringIO()
    w = csv.writer(sheet, lineterminator="\n")
    groups = [g for g in score.MAX if g != "Progress"]
    w.writerow(["bill", "name", "filed", "early score", *(f"early {g.lower()}" for g in groups), "latest score", "got to", "had a hearing", "passed a chamber", "became law", "later stories", "formula"])
    for x in r["rows"]:
        w.writerow([x["id"], x["name"], x["filed"], x["early"], *(x["groups"].get(g, 0) for g in groups), x["final"], x["reached"],
                    *("yes" if x[k] else "no" for k in ("heard", "passed", "law")), f'{x["stories"]:g}', x["formula"]])
    for name, data in (("review.csv", sheet.getvalue()), ("review.html", text)):
        with open(os.path.join(site, name), "w", encoding="utf-8") as f:
            f.write(data)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--daily", action="store_true")
    p.add_argument("--year", type=int, default=max(SESSIONS))
    a = p.parse_args()
    try:
        fresh = f'name="built" content="{datetime.date.today().isoformat()}"' in open(os.path.join(SITE, "review.html"), encoding="utf-8").read()
    except OSError:
        fresh = False
    if a.daily and fresh:
        print("Already built today")
        return
    r = build(a.year, os.path.join(record.DIR, f"{(first := a.year - 1 + a.year % 2)}-{(first + 1) % 100}"))
    write(r)
    print(f'Compared {len(r["rows"])} bills, {r["waiting"]} too new')


if __name__ == "__main__":
    main()
