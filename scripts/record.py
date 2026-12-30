"""Keep a record of how every bill's score and progress change, so a session can be reviewed once it is over.

update.py calls save() after each scoring. It adds lines to that day's file, such as history/2027-28/2027-01-11.jsonl:
one per bill that changed since the last check, holding only what changed. Nothing already written is edited.
There is one folder per two-year Legislature, because bill numbers start again after that. Two kinds of line:
  {"t": time, "formula": id, "feeds": [...], "rules": {...}}  the scoring in use from here on. `git show <id>` prints that score.py
  {"t": time, "id": "HB 1000", "score": 21, "parts": [...], "stage": 2, ...}  what changed about one bill
Besides the score it keeps the facts the score was worked out from, so review.py can score the session again with
other point values. Times are Pacific.
"""
import glob, hashlib, json, os

import score

DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "history")
KEYS = {label: key for key, (_, label) in score.SIGNALS.items()}


def formula_id():
    """Git's own id for score.py as it stands, so the exact file can be found again."""
    code = open(score.__file__, "rb").read()
    return hashlib.sha1(b"blob %d\0" % len(code) + code).hexdigest()[:12]


def before(bills):
    """What scoring uses up, taken before score.score() runs."""
    return {b["id"]: [KEYS[label] for _, label in b["signals"]] for b in bills}


def picture(b, f, signals):
    """Everything kept about one bill. Rules are stored by name, because their order in score.py may change."""
    return {"name": b["name"], "title": b["title"], "filed": b["filed"], "gone": False,
            "stage": b["stage"], "note": b["note"], "status": b["status"], "line": b["moves"][-1][1] if b["moves"] else "", "acted": b["moved"],
            "signals": signals, "words": f.get("words"), "repealed": f.get("repealed", 0), "sponsors": f.get("sponsors", 0), "both": f.get("both", False),
            "effects": [score.EFFECTS[n][1] for n in f.get("effects", [])], "subjects": [score.TEXT_SUBJECTS[n][1] for n in f.get("subjects", [])],
            "heard": f.get("heard", False), "against": f.get("against", 0),
            "news": sorted([s["date"], s["outlet"], s["url"], s["bills"]] for s in b["news"]),
            "score": b["score"], "parts": [p[:3] for p in b["parts"]]}


def lines(folder):
    """Every line recorded so far, oldest first. A damaged line is skipped, and save() then records that bill again."""
    for path in sorted(glob.glob(os.path.join(folder, "*.jsonl"))):
        for raw in open(path, encoding="utf-8"):
            try:
                line = json.loads(raw)
                line["t"]
            except (ValueError, KeyError, TypeError):
                print("Skipped a damaged line in", os.path.basename(path))
                continue
            yield line


def save(bills, facts, signals, feeds, now, folder):
    known, formula, t = {}, None, now.strftime("%Y-%m-%dT%H:%M")
    for x in lines(folder):
        if "formula" in x:
            formula = (x["formula"], x["feeds"])
        else:
            known.setdefault(x["id"], {}).update(x)
    out = []
    if formula != (formula_id(), list(feeds)):
        out.append({"t": t, "formula": formula_id(), "feeds": list(feeds), "rules": score.rules()})
    here = {b["id"]: picture(b, facts.get(b["id"], {}), signals[b["id"]]) for b in bills}
    here.update({i: {"gone": True} for i in known if i not in here})  # withdrawn or renumbered
    for i, new in here.items():
        was = known.get(i, {})
        changed = {k: v for k, v in new.items() if k not in was or was[k] != v}
        if changed:
            out.append({"t": t, "id": i, **changed})
    if out:
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, t[:10] + ".jsonl")
        # Written in one go, starting on a fresh line even if an earlier write was cut short.
        torn = os.path.exists(path) and not open(path, "rb").read().endswith(b"\n")
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n" * torn + "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out))
    print(f"Recorded {len(out)} changes")
