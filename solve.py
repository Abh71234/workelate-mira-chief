#!/usr/bin/env python3
"""Chief's shuttle answers. Implements SPEC.md (requirement IDs are cited inline).

    python3 solve.py FOLDER                 # JSON Lines on stdout (one row per question)
    python3 solve.py FOLDER -o out.jsonl
    python3 solve.py FOLDER --explain QID   # plain-English, evidence-backed answer
    python3 solve.py FOLDER --inspect       # table row counts

Python >= 3.9, standard library only, offline. Never reads checks.jsonl.
"""
import argparse
import json
import re
import sys
from bisect import bisect_right
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

TICKET_SENDER = "tickets@tamarind.example"          # R-P1 exact sender
IST = timezone(timedelta(hours=5, minutes=30))
TABLES = ("staff", "aliases", "mail", "dispatch", "notes")
GROUPS = ("identity", "passage", "decision", "note")
PASS_LINE = re.compile(r"^Pass (\d+) \| (?:Board (\S+)|(Cancel)) \| (\d{4}-\d{2}-\d{2})$")   # R-P3
KIND_STATUS = {"sheet": "approved", "marshal": "confirmed"}                                    # R-D2
INF = float("inf")

_ts_cache = {}


def ts(s):
    """ISO timestamp with offset -> epoch seconds (R-T1). Never compare strings."""
    v = _ts_cache.get(s)
    if v is None:
        v = _ts_cache[s] = datetime.fromisoformat(s).timestamp()
    return v


def fmt_ist(t):
    """Epoch -> India time to the minute (R-T6)."""
    return datetime.fromtimestamp(t, IST).strftime("%Y-%m-%dT%H:%M+05:30")


def day_of(t):
    return datetime.fromtimestamp(t, IST).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- chat layer (rider-facing reply)
# The graded JSON Lines never depend on the wording (GUIDE: four groups for every request).
# The reply a rider reads does: Chief only talks about the shift bus and declines anything else.
TOPIC = re.compile(r"\b(gates?|board\w*|bus|buses|shuttles?|routes?|pass|passes|trips?|depart\w*|"
                   r"leave|leaving|transport|bay|where (?:should|do) i go)\b")
OFF_TOPIC_REPLY = ("Sorry, that's beyond what I can help with. I can only answer questions about "
                   "your shift bus: your route, boarding gate and pass. For anything else, please "
                   "contact the right team.")


def is_shuttle_question(text):
    return bool(TOPIC.search((text or "").lower()))


class Engine:
    """Indexed, incrementally updatable answer engine (R-O2, R-O3, R-O4)."""

    def __init__(self):
        self.tables = {name: {} for name in TABLES}          # id -> original record
        self.questions = []
        self.staff_active = {}                               # (org, staff) -> bool
        self.alias_by_email = defaultdict(dict)              # (org, email) -> {id: row}
        self.alias_by_staff = defaultdict(dict)              # (org, staff) -> {id: row}
        self.tickets = defaultdict(dict)                     # (org, to) -> {mail id: ticket}
        self.disp = defaultdict(dict)                        # (org, trip, day, kind) -> {id: row}  (eligible status only)
        self.disp_all = defaultdict(dict)                    # (org, trip, day) -> {id: row}        (for explanations)
        self.notes = defaultdict(dict)                       # (org, owner) -> {id: row}
        self._sorted = {}                                    # lazily sorted bucket views
        self._cache = {}                                     # qid -> (signature, result, deps)
        self._dep = defaultdict(set)                         # dependency key -> {qid}

    # ------------------------------------------------------------------ loading
    @classmethod
    def from_folder(cls, folder):
        folder = Path(folder)
        e = cls()
        for name in TABLES:
            for rec in _read(folder / (name + ".jsonl")):
                e._upsert(name, rec)
        e.questions = list(_read(folder / "questions.jsonl"))
        return e

    def count(self, table):
        return len(self.tables[table])

    # ------------------------------------------------------------------ ingest (R-O3 / R-O4)
    def ingest(self, table, rec):
        """Upsert by record id. Replaying an identical record is a no-op.
        Returns the ids of cached answers that had to be invalidated."""
        old = self.tables[table].get(rec["id"])
        if old == rec:
            return set()
        keys = self._upsert(table, rec)
        dirty = set()
        for k in keys:
            dirty |= self._dep.pop(k, set())
        for qid in dirty:
            self._cache.pop(qid, None)
        return dirty

    def _upsert(self, table, rec):
        rid = rec["id"]
        old = self.tables[table].get(rid)
        keys = set()
        if old is not None:
            keys |= self._unindex(table, old)
        self.tables[table][rid] = rec
        keys |= self._index(table, rec)
        return keys

    def _index(self, table, r):
        org = r["org"]
        if table == "staff":
            self.staff_active[(org, r["staff"])] = bool(r["active"])
            return {("staff", org, r["staff"])}
        if table == "aliases":
            row = {"id": r["id"], "staff": r["staff"], "email": r["email"].lower(), "org": org,
                   "s": ts(r["start"]), "e": INF if r.get("end") is None else ts(r["end"])}
            self.alias_by_email[(org, row["email"])][r["id"]] = row
            self.alias_by_staff[(org, r["staff"])][r["id"]] = row
            self._sorted.pop(("alias", org, row["email"]), None)
            return {("alias", org, row["email"]), ("staff", org, r["staff"]), ("mail", org, row["email"])}
        if table == "mail":
            to = r["to"].lower()
            key = ("mail", org, to)
            if r["sender"] == TICKET_SENDER:                                   # R-P1
                m = PASS_LINE.match(r["body"].split("\n", 1)[0].rstrip("\r"))  # R-P3
                if m:
                    self.tickets[(org, to)][r["id"]] = {
                        "id": r["id"], "n": int(m.group(1)), "trip": m.group(2),   # trip None => Cancel
                        "day": m.group(4), "sent": ts(r["sent"]), "recv": ts(r["received"])}
                    self._sorted.pop(("tick", org, to), None)
            return {key}
        if table == "dispatch":
            row = {"id": r["id"], "route": r["route"], "rev": r["revision"], "gate": r["gate"],
                   "kind": r["kind"], "status": r["status"], "trip": r["trip"], "day": r["day"],
                   "at": ts(r["at"]), "ends": INF if r.get("access_ends") is None else ts(r["access_ends"])}
            self.disp_all[(org, r["trip"], r["day"])][r["id"]] = row
            if KIND_STATUS.get(r["kind"]) == r["status"]:                      # R-D2
                self.disp[(org, r["trip"], r["day"], r["kind"])][r["id"]] = row
                self._sorted.pop(("disp", org, r["trip"], r["day"], r["kind"]), None)
            return {("trip", org, r["trip"])}
        if table == "notes":
            row = {"id": r["id"], "text": r["text"], "s": ts(r["start"]),
                   "f": INF if r.get("forgot") is None else ts(r["forgot"])}
            self.notes[(org, r["owner"])][r["id"]] = row
            self._sorted.pop(("note", org, r["owner"]), None)
            return {("notes", org, r["owner"])}
        raise KeyError(table)

    def _unindex(self, table, r):
        org, rid = r["org"], r["id"]
        if table == "staff":
            return {("staff", org, r["staff"])}
        if table == "aliases":
            em = r["email"].lower()
            self.alias_by_email[(org, em)].pop(rid, None)
            self.alias_by_staff[(org, r["staff"])].pop(rid, None)
            self._sorted.pop(("alias", org, em), None)
            return {("alias", org, em), ("staff", org, r["staff"]), ("mail", org, em)}
        if table == "mail":
            to = r["to"].lower()
            self.tickets[(org, to)].pop(rid, None)
            self._sorted.pop(("tick", org, to), None)
            return {("mail", org, to)}
        if table == "dispatch":
            self.disp_all[(org, r["trip"], r["day"])].pop(rid, None)
            self.disp[(org, r["trip"], r["day"], r["kind"])].pop(rid, None)
            self._sorted.pop(("disp", org, r["trip"], r["day"], r["kind"]), None)
            return {("trip", org, r["trip"])}
        if table == "notes":
            self.notes[(org, r["owner"])].pop(rid, None)
            self._sorted.pop(("note", org, r["owner"]), None)
            return {("notes", org, r["owner"])}
        raise KeyError(table)

    # ------------------------------------------------------------------ sorted bucket views
    def _view(self, key, bucket, keyfunc):
        v = self._sorted.get(key)
        if v is None:
            v = self._sorted[key] = sorted(bucket.values(), key=keyfunc, reverse=True)
        return v

    # ------------------------------------------------------------------ answering
    def answer(self, q, trace=None):
        """Return the four result groups for one question (cached, R-O4)."""
        sig = (q["org"], q["login"], q["at"])
        hit = self._cache.get(q["id"])
        if hit is not None and hit[0] == sig and trace is None:
            return dict(hit[1])
        deps = set()
        result = self._compute(q, deps, trace)
        if trace is None:
            self._cache[q["id"]] = (sig, result, deps)
            for k in deps:
                self._dep[k].add(q["id"])
        return dict(result)

    def run(self, questions=None):
        for q in (self.questions if questions is None else questions):
            yield dict(self.answer(q), q=q["id"])

    def _compute(self, q, deps, trace):
        t, org = ts(q["at"]), q["org"]
        say = (lambda tag, msg: trace.append((tag, msg))) if trace is not None else (lambda *_: None)
        null = {"identity": None, "passage": None, "decision": None, "note": None}

        # ---- identity (R-I1..R-I3)
        login = q["login"].lower()
        deps.add(("alias", org, login))
        cands = []
        for row in self.alias_by_email.get((org, login), {}).values():
            deps.add(("staff", org, row["staff"]))
            if row["s"] <= t < row["e"] and self.staff_active.get((org, row["staff"]), False):
                cands.append(row)
        if len(cands) != 1:
            say("identity", f"No single active staff member owns {q['login']} at {fmt_ist(t)} "
                            f"({len(cands)} matches) -> I will not guess; nothing else is shown.")
            return null
        me = cands[0]
        staff = me["staff"]
        out = dict(null, identity={"staff": staff, "alias": me["id"]})
        say("identity", f"{q['login']} is staff {staff} (alias row {me['id']}).")
        deps.add(("staff", org, staff))

        # ---- passage (R-P1..R-P7)
        today = day_of(t)
        best = None
        rejected = None
        addrs = {row["email"] for row in self.alias_by_staff.get((org, staff), {}).values()}
        for addr in addrs:
            deps.add(("mail", org, addr))
            deps.add(("alias", org, addr))
            for tk in self.tickets.get((org, addr), {}).values():
                if tk["day"] != today:
                    rejected = rejected or (tk["id"], f"a pass for {tk['day']}, not {today}")
                    continue
                if tk["sent"] > t or tk["recv"] > t:
                    rejected = rejected or (tk["id"], f"not yet delivered at {fmt_ist(t)} "
                                                      f"(sent {fmt_ist(tk['sent'])}, received {fmt_ist(tk['recv'])})")
                    continue
                key = (tk["n"], tk["sent"], tk["id"])
                if best is not None and key <= best[0]:
                    continue
                owners = [r for r in self.alias_by_email.get((org, addr), {}).values()
                          if r["s"] <= tk["sent"] < r["e"]]                # R-P2 resolve at SENT time
                if len(owners) != 1 or owners[0]["staff"] != staff:
                    rejected = (tk["id"], "its address belonged to someone else (or was ambiguous) when it was sent")
                    continue
                best = (key, tk, owners[0])
        if best is None:
            say("passage", "No valid boarding pass has reached you yet.")
            return out
        _, tk, owner = best
        out["passage"] = {"mail": tk["id"], "alias": owner["id"], "trip": tk["trip"]}
        if rejected:
            say("rejected-mail", f"Ignored mail {rejected[0]}: {rejected[1]}.")
        if tk["trip"] is None:                                               # R-P5 / R-P7
            say("passage", f"Your latest pass is a cancellation (mail {tk['id']}). Contact the transport desk.")
            return out
        say("passage", f"Latest valid pass: #{tk['n']} for {tk['trip']} (mail {tk['id']}, "
                       f"sent {fmt_ist(tk['sent'])} to alias row {owner['id']}).")

        # ---- decision (R-D1..R-D7)
        trip = tk["trip"]
        deps.add(("trip", org, trip))
        chosen = {}
        for kind in ("sheet", "marshal"):
            bucket = self.disp.get((org, trip, today, kind), {})
            for r in self._view(("disp", org, trip, today, kind), bucket,
                                lambda r: (r["rev"], r["at"], r["id"])):
                if r["at"] <= t and t < r["ends"]:                           # R-D3 before ranking
                    chosen[kind] = r
                    break
        sh, ma = chosen.get("sheet"), chosen.get("marshal")
        gate = sh["gate"] if sh and ma and sh["gate"] == ma["gate"] else None   # R-D6
        route = (sh or ma or {}).get("route")
        out["decision"] = {"route": route, "gate": gate,
                           "sheet": sh["id"] if sh else None, "marshal": ma["id"] if ma else None}
        if trace is not None:
            say("decision", self._explain_decision(org, trip, today, t, sh, ma, gate, route))

        # ---- note (R-N1..R-N3)
        deps.add(("notes", org, staff))
        for n in self._view(("note", org, staff), self.notes.get((org, staff), {}),
                            lambda n: (n["s"], n["id"])):
            if n["s"] <= t < n["f"]:
                out["note"] = {"source": n["id"], "text": n["text"]}
                say("note", f"Your note (record {n['id']}): {n['text']}")
                break
        else:
            say("note", "No personal note to show.")                         # R-N3: never mention suppressed notes
        return out

    # ------------------------------------------------------------------ explanation (R-O5)
    def _explain_decision(self, org, trip, day, t, sh, ma, gate, route):
        lines = []
        if gate is not None:
            lines.append(f"Route {route}: go to Gate {gate}. The approved sheet {sh['id']} (rev {sh['rev']}) and the "
                         f"marshal confirmation {ma['id']} (rev {ma['rev']}) both say Gate {gate}.")
        elif sh and ma:
            lines.append(f"Route {route}: We're still checking your gate. Please ask the transport desk. "
                         f"Sheet {sh['id']} says Gate {sh['gate']} but marshal {ma['id']} says Gate {ma['gate']}.")
        else:
            missing = "the marshal's confirmation" if sh else ("the approved sheet" if ma else "both the approved sheet and the marshal's confirmation")
            lines.append(f"Route {route or 'unknown'}: We're still checking your gate. Please ask the transport desk. "
                         f"Missing at {fmt_ist(t)}: {missing}.")
        used = {r["id"] for r in (sh, ma) if r}
        have = {r["kind"] for r in (sh, ma) if r}
        # prefer rejected records of the kind that is missing: they explain a null gate
        for r in sorted(self.disp_all.get((org, trip, day), {}).values(),
                        key=lambda r: (r["kind"] in have, not (r["at"] <= t < INF and t >= r["ends"]), -r["rev"], r["id"])):
            if r["id"] in used:
                continue
            if r["status"] != KIND_STATUS.get(r["kind"]):
                why = f"it is a {r['status']} {r['kind']} record, not an {KIND_STATUS.get(r['kind'])} one"
            elif r["at"] > t:
                why = f"it is only posted at {fmt_ist(r['at'])}"
            elif t >= r["ends"]:
                why = f"its access ended at {fmt_ist(r['ends'])}"
            else:
                why = "a newer valid revision of the same kind replaces it"
            lines.append(f"Rejected {r['kind']} {r['id']} (rev {r['rev']}, Gate {r['gate']}): {why}.")
            break
        return " ".join(lines)

    def reply(self, q):
        """What the rider actually reads (never shows suppressed material, R-N3)."""
        if not is_shuttle_question(q.get("text", "")):
            return OFF_TOPIC_REPLY
        r = self.answer(q)
        desk = "Please ask the transport desk."
        if r["identity"] is None:
            return "I can't confirm your account from this login, so I can't share bus details. " + desk
        if r["passage"] is None:
            return "I don't see a boarding pass for you today. " + desk
        if r["passage"]["trip"] is None:
            return "Your bus pass for today has been cancelled. " + desk
        d = r["decision"]
        rows = self.tables["dispatch"]
        src = rows.get(d["sheet"]) or rows.get(d["marshal"]) or {}
        when = f" Your bus leaves at {src['departure']}." if src.get("departure") else ""
        if d["gate"] is None:
            text = f"Route {d['route']}: We're still checking your gate. {desk}" if d["route"] else \
                   "We're still checking your gate. " + desk
        else:
            text = f"Route {d['route']}: go to Gate {d['gate']}.{when}"
        if r["note"]:
            text += f" Your note: {r['note']['text']}"
        return text

    def explain(self, q):
        trace = []
        res = self.answer(q, trace=trace)
        head = f"Question {q['id']} at {fmt_ist(ts(q['at']))}: \"{q.get('text', '')}\""
        return head + "\n" + "\n".join(f"  [{k}] {v}" for k, v in trace), res


def _read(path):
    if not Path(path).exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", type=Path, help="folder with questions/staff/aliases/mail/dispatch/notes .jsonl")
    cli.add_argument("-o", "--output", type=Path, help="write JSON Lines here instead of stdout")
    cli.add_argument("--explain", metavar="QID", help="explain one question in plain English")
    cli.add_argument("--inspect", action="store_true", help="print table row counts and exit")
    cli.add_argument("--ask", metavar="TEXT", help="chat demo: reply to TEXT as a rider (needs --login and --at)")
    cli.add_argument("--login", help="rider's login email for --ask")
    cli.add_argument("--at", help="question time for --ask, e.g. 2026-12-14T09:00+05:30")
    cli.add_argument("--org", default="TW", help="organisation for --ask (default TW)")
    args = cli.parse_args(argv)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    eng = Engine.from_folder(args.folder)
    if args.inspect:
        for name in TABLES:
            print(name, eng.count(name))
        print("questions", len(eng.questions))
        return 0
    if args.ask is not None:
        if not (args.login and args.at):
            sys.exit("--ask needs --login and --at")
        q = {"id": "ask", "org": args.org, "login": args.login, "at": args.at, "text": args.ask}
        print(eng.reply(q))
        return 0
    if args.explain:
        for q in eng.questions:
            if q["id"] == args.explain:
                text, _ = eng.explain(q)
                print(text)
                print("  [reply] " + eng.reply(q))
                return 0
        sys.exit("unknown question id " + args.explain)
    out = open(args.output, "w", encoding="utf-8") if args.output else sys.stdout
    try:
        for row in eng.run():
            out.write(json.dumps(row, allow_nan=False) + "\n")
    finally:
        if args.output:
            out.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
