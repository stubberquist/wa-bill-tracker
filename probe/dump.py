"""Print 2025-26 bills, status changes, texts, sponsors, votes and hearings as compressed JSON, for an offline test."""
import sys, json, re, zlib, base64, datetime, concurrent.futures as cf
sys.path.insert(0, "scripts")
import update as u, score
L, call, BI = u.local, u.call, "2025-26"
def out(name, obj):
    s = base64.b64encode(zlib.compress(json.dumps(obj, separators=(",", ":")).encode(), 9)).decode()
    for i in range(0, len(s), 4000): print("DUMP", name, s[i:i+4000])
    print("SIZE", name, len(obj), len(s), flush=True)
def tries(fn, *a, **k):
    for n in range(3):
        try: return fn(*a, **k)
        except Exception as e: err = e
    print("FAIL", a, str(k)[:120], repr(err)[:120], flush=True)
print("OPS", sorted(set(re.findall(r'operation name="(\w*(?:Status|Hearing|RollCall)\w*)"', u.fetch(u.BASE + "LegislationService.asmx?WSDL").decode()))))
recs = call("LegislationService.asmx/GetLegislationIntroducedSince", sinceDate="2024-12-01")
F = ["BillId","BillNumber","SubstituteVersion","EngrossedVersion","ShortLegislationType","OriginalAgency","LongDescription","ShortDescription","IntroducedDate","ActionDate","Status","HistoryLine","Sponsor","PrimeSponsorID","RequestedByGovernor","RequestedByDepartment","RequestedByOther","Veto","Biennium"]
R = []
for r in recs:
    d = {}
    for f in F: d[f] = L(r, f)
    d["ShortLegislationType"] = next((c.text.strip() for c in r.iter() if c.tag.rsplit("}",1)[-1]=="ShortLegislationType" and not len(c)), "")
    if d["ShortLegislationType"] in u.KINDS: R.append(d)
out("records", R)
out("members", [[L(m,"Id"), L(m,"Party")] for m in call("SponsorService.asmx/GetSponsors", biennium=BI)])
bills = {}
for d in R: bills[d["BillNumber"]] = d["OriginalAgency"][:1] + d["ShortLegislationType"] + " " + d["BillNumber"]
# Status changes
ch, d = [], datetime.date(2024, 12, 1)
sample = None
while d < datetime.date(2026, 5, 1):
    e = d + datetime.timedelta(6)
    got = tries(call, "LegislationService.asmx/GetLegislativeStatusChangesByDateRange", biennium=BI, beginDate=d.isoformat(), endDate=e.isoformat())
    for c in got or []:
        if sample is None:
            import xml.etree.ElementTree as ET
            sample = ET.tostring(c).decode(); print("SAMPLE", sample[:1500])
        ch.append([L(c,"BillId"), L(c,"ActionDate"), L(c,"Status"), L(c,"HistoryLine"), L(c, "AmendedByOppositeBody")])
    d = e + datetime.timedelta(1)
out("changes", ch)
docs = {L(d,"Name"): L(d,"HtmUrl") for d in call("LegislativeDocumentService.asmx/GetAllDocumentsByClass", biennium=BI, documentClass="Bills")}
members = {L(m,"Id"): L(m,"Party") for m in call("SponsorService.asmx/GetSponsors", biennium=BI)}
def one(n):
    f = {}
    url = docs.get(n, "")
    if url:
        url = url.replace("http:","https:").replace("/Htm/","/Xml/").replace(".htm",".xml").replace(" ","%20")
        f.update(tries(lambda x: score.read_text(u.fetch(x)), url) or {})
    who = tries(call, "LegislationService.asmx/GetSponsors", biennium=BI, billId=bills[n]) or []
    f.update(sponsors=len(who), both={"D","R"} <= {members.get(L(p,"Id")) for p in who})
    return bills[n], f
with cf.ThreadPoolExecutor(6) as ex: out("facts", dict(ex.map(one, sorted(bills))))
passed = {re.sub(r"\D","",c[0]) for c in ch if re.search(r"final passage|third reading, (passed|adopted)", c[3], re.I)} & set(bills)
def votes(n):
    v = tries(call, "LegislationService.asmx/GetRollCalls", biennium=BI, billNumber=n) or []
    o = []
    for x in v:
        yes, no = (int(next((L(c,"Count") for c in x if c.tag.endswith(k)), "") or 0) for k in ("YeaVotes","NayVotes"))
        o.append([L(x,"Motion"), L(x,"VoteDate")[:10], yes, no])
    return bills[n], o
with cf.ThreadPoolExecutor(6) as ex: out("votes", dict(ex.map(votes, sorted(passed))))
hear = []
def meet(m):
    items = tries(call, "CommitteeMeetingService.asmx/GetCommitteeMeetingItems", agendaId=L(m,"AgendaId")) or []
    return [[L(m,"Date")[:10], re.sub(r"\D","",L(i,"BillId")), L(i,"HearingType"), L(i,"HearingTypeDescription")[:30]] for i in items if L(i,"BillId")]
ms = []
for a, b in [("2025-01-13","2025-02-28"),("2025-03-01","2025-04-27"),("2026-01-12","2026-03-12")]:
    ms += [m for m in tries(call, "CommitteeMeetingService.asmx/GetCommitteeMeetings", beginDate=a, endDate=b) or [] if L(m,"Cancelled") != "true"]
with cf.ThreadPoolExecutor(6) as ex:
    for x in ex.map(meet, ms): hear += x
out("hearings", hear)
