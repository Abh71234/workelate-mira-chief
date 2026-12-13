#!/usr/bin/env python3
"""Chief web app (APP-SPEC.md). Standard library only.

    python app.py                       # pilot data, http://127.0.0.1:8000
    python app.py data/10000/shuttle --port 8080
Set GEMINI_API_KEY first if you want unclear wording understood by Gemini (optional).
"""
import argparse
import json
import re
import secrets
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from solve import Engine, ts  # noqa: E402
from assistant import Assistant, DEFAULT_MODEL, walk_minutes  # noqa: E402
import os  # noqa: E402

SERVICE_DAY = "2026-12-14"
DEFAULT_AT = "2026-12-14T08:52+05:30"
MAX_BODY = 16 * 1024                                                     # U-13


class App:
    """Everything the HTTP layer needs; testable without a socket."""

    def __init__(self, folder, llm=None):
        self.folder, self.llm = folder, llm
        self.test_mode = llm is not None
        self.load()

    def load(self):
        """(Re)load the original data; drops simulated changes (U-27)."""
        self.engine = Engine.from_folder(self.folder)
        self.bot = Assistant(self.engine, **({"llm": self.llm} if self.llm else {}))
        self.sim = 0
        self.lock = threading.Lock()                                     # U-14
        self.sessions = {}                                               # token -> {login, org, name}
        self.known = {}                                                  # (org, email) -> staff ids
        for a in self.engine.tables["aliases"].values():
            self.known.setdefault((a["org"], a["email"].lower()), set()).add(a["staff"])
        self.names = {(s["org"], s["staff"]): s["name"] for s in self.engine.tables["staff"].values()}

    # ---------------------------------------------------------------- sign-in (U-1..U-4)
    def login(self, login, org="TW"):
        login, org = (login or "").strip(), (org or "TW").strip() or "TW"
        staff = self.known.get((org, login.lower()))
        if not staff:
            return None
        names = sorted({self.names.get((org, s), "") for s in staff} - {""})
        token = secrets.token_urlsafe(24)
        self.sessions[token] = {"login": login, "org": org, "name": " / ".join(names) or login,
                                "location": None, "last": None, "lang": "en", "mem_at": None}
        s = self.sessions[token]
        return {"login": s["login"], "org": s["org"], "name": s["name"], "token": token}

    def logout(self, token):
        return self.sessions.pop(token, None) is not None

    def samples(self, n=6):
        seen, out = set(), []
        preferred = ["mira.sen@tamarind.example"]
        logins = preferred + [q["login"] for q in self.engine.questions]
        for lg in logins:
            key = ("TW", lg.lower())
            if key in seen or key not in self.known:
                continue
            seen.add(key)
            staff = sorted(self.known[key])
            out.append({"login": lg.lower(), "org": "TW", "name": self.names.get(("TW", staff[0]), lg)})
            if len(out) >= n:
                break
        has_key = bool(os.environ.get("GEMINI_API_KEY", "").strip()) and not self.test_mode
        model = (os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL) if has_key else None
        return {"samples": out, "date": SERVICE_DAY, "default_at": DEFAULT_AT, "model": model}

    # ---------------------------------------------------------------- asking (U-5..U-8)
    @staticmethod
    def valid_time(at):
        try:
            t = datetime.fromisoformat(at)
        except (TypeError, ValueError):
            return False
        return t.tzinfo is not None and at.startswith(SERVICE_DAY)

    def q(self, session, at, text=""):
        return {"id": f"ui:{session['org']}:{session['login'].lower()}:{at}", "org": session["org"],
                "login": session["login"], "at": at, "text": (text or "")[:500]}

    @staticmethod
    def rewind(session, at):
        """U-29: memory is stamped with its time; a question for an earlier time forgets it."""
        if session["mem_at"] is not None and ts(at) < session["mem_at"]:
            session.update(location=None, last=None, mem_at=None)
            return True
        return False

    @staticmethod
    def remember(session, f, at, goes_there=True):
        """What Chief has now told the rider, and where they will be (U-23, U-26)."""
        session["mem_at"] = max(ts(at), session["mem_at"] or 0)
        session["last"] = (f["status"], f["gate"], f["departure"], f["route"])
        if goes_there and f["status"] in ("confirmed", "move"):
            session["location"] = f["gate"]                 # they go to the gate Chief sent them to

    def ask(self, session, text, at):
        q = self.q(session, at, text)
        with self.lock:
            rewound = self.rewind(session, at)
            reply, how, facts = self.bot.respond_full(q, session["location"])
            self._at = at
            ev = self.evidence(self.engine.answer(q), session["org"])
            self.remember(session, facts, at)
        session["lang"] = "hi" if any("\u0900" <= ch <= "\u097f" for ch in text or "") else "en"
        ev.update(understood_via=how, status=facts["status"], from_gate=facts["from_gate"],
                  arrive_by=facts["arrive_by"], walk_minutes=facts["walk_minutes"])
        return {"reply": reply, "how": how, "evidence": ev, "rewound": rewound}

    def status(self, session, at):
        """Poll: alert once when the rider's situation changed from what Chief last told them (U-26)."""
        with self.lock:
            rewound = self.rewind(session, at)
            f = self.bot.decide(self.q(session, at), session["location"])
            last, alert = session["last"], None
            now = (f["status"], f["gate"], f["departure"], f["route"])
            lang, s = session["lang"], f["status"]
            if last is None:
                # first check (sign-in or clock moved back): post the current status as the morning update
                alert = {"kind": "current", "text": Assistant.template(f, lang)}
                self.remember(session, f, at)
            elif now != last:
                kind, late = None, False
                if s in ("move", "too_late"):
                    kind = s
                elif s == "departed" and last[0] != "departed":
                    kind = "departed"
                elif s == "checking" and last[0] in ("confirmed", "move"):
                    kind, f = "changing", dict(f, status="changing")
                elif s == "confirmed" and (last[0] not in ("confirmed", "move") or (f["route"], f["gate"]) != (last[3], last[1])):
                    # gate newly confirmed, or a different bus/gate while we don't know where the rider stands
                    walk = walk_minutes()
                    leave_t = ts(f"{SERVICE_DAY}T{f['departure']}+05:30") - walk * 60
                    late = ts(at) > leave_t
                    kind = "confirmed_late" if late else "confirmed_now"
                    f = dict(f, status=kind, walk_minutes=walk,
                             leave_by=datetime.fromtimestamp(leave_t, datetime.fromisoformat(at).tzinfo).strftime("%H:%M"))
                elif s == "confirmed" and last[2] != f["departure"]:
                    kind, f = "rescheduled", dict(f, status="rescheduled")
                if kind:
                    alert = {"kind": kind, "text": Assistant.template(f, lang)}
                    self.remember(session, dict(f, status=s), at, goes_there=not late)
            self._at = at
            ev = self.evidence(self.engine.answer(self.q(session, at)), session["org"])
        ev.update(status=f["status"] if f["status"] not in ("changing", "rescheduled", "confirmed_now", "confirmed_late") else ev["status"],
                  from_gate=f["from_gate"], arrive_by=f["arrive_by"], walk_minutes=f["walk_minutes"])
        return {"alert": alert, "evidence": ev, "rewound": rewound}

    def change(self, session, at, gate, departure=None, confirm=True):
        """Simulated live change for the rider's current trip (U-27). Memory only."""
        with self.lock:
            r = self.engine.answer(self.q(session, at))
            if not (r["passage"] and r["passage"]["trip"]):
                return None
            trip, org = r["passage"]["trip"], session["org"]
            rows = [d for d in self.engine.tables["dispatch"].values()
                    if d["org"] == org and d["trip"] == trip and d["day"] == SERVICE_DAY]
            base = next((d for d in rows if d["kind"] == "sheet"), rows[0] if rows else None)
            if base is None:
                return None
            self.sim += 1
            made = {}
            for kind, status in (("sheet", "approved"), ("marshal", "confirmed")):
                if kind == "marshal" and not confirm:
                    continue
                rev = max([d["revision"] for d in rows if d["kind"] == kind] or [0]) + 1
                rec = {"id": f"sim{self.sim}-{kind}", "org": org, "trip": trip, "route": base["route"],
                       "day": SERVICE_DAY, "at": at, "revision": rev, "kind": kind, "status": status,
                       "gate": gate, "access_ends": None, "departure": departure or base["departure"]}
                self.engine.ingest("dispatch", rec)
                made[kind] = rec["id"]
        return {"ok": True, "sheet": made.get("sheet"), "marshal": made.get("marshal")}

    def why_missing(self, org, trip, kind, at):
        """Plain reason why no record of this kind counts at this time (for the evidence panel)."""
        want = "approved" if kind == "sheet" else "confirmed"
        t = ts(at)
        rows = [d for d in self.engine.tables["dispatch"].values()
                if d["org"] == org and d["trip"] == trip and d["day"] == SERVICE_DAY
                and d["kind"] == kind and d["status"] == want]
        hm = lambda x: datetime.fromtimestamp(ts(x), tz).strftime("%H:%M")
        tz = datetime.fromisoformat(at).tzinfo
        expired = [d for d in rows if d["access_ends"] and ts(d["access_ends"]) <= t and ts(d["at"]) <= t]
        future = [d for d in rows if ts(d["at"]) > t]
        if expired:
            last = max(expired, key=lambda d: (ts(d["access_ends"]), d["revision"]))
            why = f"last one (Gate {last['gate']}) expired at {hm(last['access_ends'])}"
        elif not rows:
            why = f"no {want} {kind} for today"
        else:
            why = "none posted yet"
        if future:
            nxt = min(future, key=lambda d: ts(d["at"]))
            why += f"; next one posted at {hm(nxt['at'])}"
        return "none valid: " + why

    def evidence(self, r, org):
        """Only ids and facts the rider is entitled to see; never suppressed material (U-8)."""
        ev = {"identity": r["identity"], "pass": None, "trip": None, "route": None,
              "sheet": None, "marshal": None, "gate": None, "departure": None, "status": "unknown"}
        if r["identity"] is None:
            ev["status"] = "no_identity"
            return ev
        if r["passage"] is None:
            ev["status"] = "no_pass"
            return ev
        mail = self.engine.tables["mail"].get(r["passage"]["mail"], {})
        first = (mail.get("body") or "").split("\n", 1)[0]
        ev["pass"] = {"mail": r["passage"]["mail"], "line": first}
        ev["trip"] = r["passage"]["trip"]
        if ev["trip"] is None:
            ev["status"] = "cancelled"
            return ev
        d, rows = r["decision"], self.engine.tables["dispatch"]
        for kind in ("sheet", "marshal"):
            rid = d[kind]
            if rid:
                row = rows[rid]
                ev[kind] = {"id": rid, "gate": row["gate"], "revision": row["revision"], "posted": row["at"]}
                ev["departure"] = row.get("departure")
            else:
                ev[kind + "_why"] = self.why_missing(org, ev["trip"], kind, self._at)
        ev["route"], ev["gate"] = d["route"], d["gate"]
        ev["status"] = "confirmed" if d["gate"] is not None else "checking"
        return ev


def make_handler(app):
    page_path = HERE / "web" / "index.html"

    class Handler(BaseHTTPRequestHandler):
        server_version = "Chief/1"

        def log_message(self, fmt, *args):                      # keep the terminal quiet
            pass

        def send(self, code, obj=None, body=None, ctype="application/json; charset=utf-8"):
            data = body if body is not None else json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def session(self):
            auth = self.headers.get("Authorization", "")
            token = auth[7:] if auth.startswith("Bearer ") else ""
            return token, app.sessions.get(token)

        def body(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return "too_big"
            try:
                return json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, UnicodeDecodeError):
                return None

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                return self.send(200, body=page_path.read_bytes(), ctype="text/html; charset=utf-8")
            if self.path == "/api/samples":
                return self.send(200, app.samples())
            return self.send(404, {"error": "Not found"})

        def do_POST(self):
            b = self.body()
            if b == "too_big":
                return self.send(413, {"error": "Request too large"})
            if not isinstance(b, dict):
                return self.send(400, {"error": "Malformed request"})
            if self.path == "/api/login":
                s = app.login(b.get("login"), b.get("org"))
                if not s:
                    return self.send(401, {"error": "We don't recognise this email for this company."})
                return self.send(200, s)
            token, s = self.session()
            if not s:
                return self.send(401, {"error": "Please sign in first."})
            if self.path == "/api/logout":
                app.logout(token)
                return self.send(200, {"ok": True})
            if self.path == "/api/status":
                at = b.get("at") or DEFAULT_AT
                if not app.valid_time(at):
                    return self.send(400, {"error": f"Time must be on {SERVICE_DAY}, like {DEFAULT_AT}"})
                return self.send(200, app.status(s, at))
            if self.path == "/api/demo/reset":
                with app.lock:
                    app.load()
                for sess in app.sessions.values():
                    sess.update(location=None, last=None, mem_at=None)
                return self.send(200, {"ok": True})
            if self.path == "/api/demo/change":
                at = b.get("at") or DEFAULT_AT
                gate, dep = b.get("gate"), b.get("departure") or None
                if not app.valid_time(at) or not isinstance(gate, int) or not 1 <= gate <= 99 \
                        or (dep is not None and not re.fullmatch(r"[0-2]\d:[0-5]\d", str(dep))):
                    return self.send(400, {"error": "Give a gate 1-99, an optional departure HH:MM and a valid time."})
                res = app.change(s, at, gate, dep, bool(b.get("confirm", True)))
                if not res:
                    return self.send(409, {"error": "This rider has no trip at that time."})
                return self.send(200, res)
            if self.path == "/api/ask":
                at = b.get("at") or DEFAULT_AT
                if not app.valid_time(at):
                    return self.send(400, {"error": f"Time must be on {SERVICE_DAY}, like {DEFAULT_AT}"})
                return self.send(200, app.ask(s, b.get("text"), at))
            return self.send(404, {"error": "Not found"})

    return Handler


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("folder", nargs="?", default=str(HERE / "data" / "1000" / "shuttle"))
    cli.add_argument("--port", type=int, default=8000)
    args = cli.parse_args(argv)
    app = App(args.folder)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(app))        # U-12 local only
    print(f"Chief is running at http://127.0.0.1:{srv.server_address[1]}  (data: {args.folder})")
    print("Replies: " + (f"Gemini {os.environ.get('GEMINI_MODEL') or DEFAULT_MODEL} with safety guard"
                         if os.environ.get("GEMINI_API_KEY", "").strip() else "fixed templates (no GEMINI_API_KEY in .env)"))
    print("Press Ctrl+C to stop.")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
