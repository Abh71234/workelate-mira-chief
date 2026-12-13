#!/usr/bin/env python3
"""Naive baseline: for every question, linearly scan every table (no indexes, no cache).
Same rules as SPEC.md; deliberately slow so the entry's speed-up is measurable."""
import json, re, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
IST = timezone(timedelta(hours=5, minutes=30))
T = lambda s: datetime.fromisoformat(s)
def rd(p):
    with open(p, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]
def main(folder):
    folder = Path(folder)
    staff, al, mail, dis, notes, qs = (rd(folder / f"{n}.jsonl") for n in ("staff", "aliases", "mail", "dispatch", "notes", "questions"))
    pat = re.compile(r"^Pass (\d+) \| (?:Board (\S+)|(Cancel)) \| (\d{4}-\d{2}-\d{2})$")
    import os
    lim = int(os.environ.get("LIMIT", "0")) or len(qs)   # LIMIT=n: answer only the first n questions (for extrapolation)
    for q in qs[:lim]:
        t, org = T(q["at"]), q["org"]; today = t.astimezone(IST).strftime("%Y-%m-%d")
        res = {"q": q["id"], "identity": None, "passage": None, "decision": None, "note": None}
        c = [a for a in al if a["org"] == org and a["email"].lower() == q["login"].lower() and T(a["start"]) <= t and (a["end"] is None or t < T(a["end"]))
             and any(s["org"] == org and s["staff"] == a["staff"] and s["active"] for s in staff)]
        if len(c) == 1:
            me = c[0]; res["identity"] = {"staff": me["staff"], "alias": me["id"]}; best = None
            mine = {a["email"].lower() for a in al if a["org"] == org and a["staff"] == me["staff"]}   # linear scan per question
            for m in mail:
                if m["org"] != org or m["sender"] != "tickets@tamarind.example" or m["to"].lower() not in mine: continue
                mm = pat.match(m["body"].split("\n", 1)[0])
                if not mm or mm.group(4) != today or T(m["sent"]) > t or T(m["received"]) > t: continue
                own = [a for a in al if a["org"] == org and a["email"].lower() == m["to"].lower() and T(a["start"]) <= T(m["sent"]) and (a["end"] is None or T(m["sent"]) < T(a["end"]))]
                if len(own) != 1 or own[0]["staff"] != me["staff"]: continue
                k = (int(mm.group(1)), T(m["sent"]), m["id"])
                if best is None or k > best[0]: best = (k, m, own[0], mm.group(2))
            if best:
                res["passage"] = {"mail": best[1]["id"], "alias": best[2]["id"], "trip": best[3]}
                if best[3]:
                    ch = {}
                    for kind, st in (("sheet", "approved"), ("marshal", "confirmed")):
                        ok = [d for d in dis if d["org"] == org and d["trip"] == best[3] and d["day"] == today and d["kind"] == kind and d["status"] == st
                              and T(d["at"]) <= t and (d["access_ends"] is None or t < T(d["access_ends"]))]
                        ch[kind] = max(ok, key=lambda d: (d["revision"], T(d["at"]), d["id"])) if ok else None
                    sh, ma = ch["sheet"], ch["marshal"]
                    res["decision"] = {"route": (sh or ma or {}).get("route"), "gate": sh["gate"] if sh and ma and sh["gate"] == ma["gate"] else None,
                                       "sheet": sh and sh["id"], "marshal": ma and ma["id"]}
                    ok = [n for n in notes if n["org"] == org and n["owner"] == me["staff"] and T(n["start"]) <= t and (n["forgot"] is None or t < T(n["forgot"]))]
                    n = max(ok, key=lambda n: (T(n["start"]), n["id"])) if ok else None
                    res["note"] = {"source": n["id"], "text": n["text"]} if n else None
                else:
                    res["decision"] = None
        print(json.dumps(res))
main(sys.argv[1])
