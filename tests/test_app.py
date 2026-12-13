"""Executable form of APP-SPEC.md (U-* requirements, UA-* scenarios). Runs a real local server on a free port."""
import json, sys, threading, unittest, urllib.error, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import App, make_handler  # noqa: E402

PILOT = ROOT / "data" / "1000" / "shuttle"


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class WebApp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))   # never touches the network
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(cls.app))
        cls.base = f"http://127.0.0.1:{cls.srv.server_address[1]}"
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def call(self, path, body=None, token=None, raw=None):
        data = raw if raw is not None else (None if body is None else json.dumps(body).encode())
        req = urllib.request.Request(self.base + path, data=data, method="POST" if data is not None else "GET",
                                     headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b"{}") if "json" in r.headers.get("Content-Type", "") else r.read()
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b"{}")

    def mira(self):
        code, s = self.call("/api/login", {"login": "MIRA.SEN@tamarind.example", "org": "TW"})
        self.assertEqual(code, 200)
        return s["token"]

    def test_page_served(self):                                            # U-9 U-12
        code, body = self.call("/")
        self.assertEqual(code, 200); self.assertIn(b"Chief", body)

    def test_samples(self):                                                # U-10
        code, s = self.call("/api/samples")
        self.assertEqual(s["samples"][0]["login"], "mira.sen@tamarind.example")

    def test_UA1_0852_check_with_desk(self):                               # U-5 U-7
        code, r = self.call("/api/ask", {"text": "Which gate?", "at": "2026-12-14T08:52+05:30"}, self.mira())
        self.assertEqual(code, 200)
        self.assertIn("still checking your gate", r["reply"])
        ev = r["evidence"]
        self.assertEqual((ev["status"], ev["sheet"]["id"], ev["sheet"]["gate"], ev["marshal"]), ("checking", "xbc3fdffec541", 7, None))

    def test_UA2_0853_gate_7(self):
        code, r = self.call("/api/ask", {"text": "Which gate?", "at": "2026-12-14T08:53+05:30"}, self.mira())
        self.assertTrue(r["reply"].startswith("Route R017: go to Gate 7. Your bus leaves at 09:10."))
        self.assertEqual((r["evidence"]["status"], r["evidence"]["gate"]), ("confirmed", 7))

    def test_UA3_forgotten_note_never_leaks(self):                         # U-8
        code, r = self.call("/api/ask", {"text": "Which gate?", "at": "2026-12-14T08:54+05:30"}, self.mira())
        self.assertNotIn("kiosk", json.dumps(r).lower())

    def test_UA4_unclear_falls_back_safely(self):
        code, r = self.call("/api/ask", {"text": "What's for lunch?", "at": "2026-12-14T09:00+05:30"}, self.mira())
        self.assertTrue(r["reply"].startswith("I'm not sure I understood")); self.assertIn("Gate 7", r["reply"])

    def test_UA5_unknown_email(self):                                      # U-1
        code, r = self.call("/api/login", {"login": "nobody@tamarind.example", "org": "TW"})
        self.assertEqual(code, 401); self.assertIn("don't recognise", r["error"])

    def test_UA6_no_token(self):                                           # U-3
        self.assertEqual(self.call("/api/ask", {"text": "Which gate?"})[0], 401)
        self.assertEqual(self.call("/api/ask", {"text": "Which gate?"}, token="forged")[0], 401)

    def test_UA7_bad_time(self):                                           # U-6
        t = self.mira()
        for bad in ("tomorrow", "2026-12-15T08:52+05:30", "2026-12-14T08:52"):
            self.assertEqual(self.call("/api/ask", {"text": "x", "at": bad}, t)[0], 400)

    def test_logout_ends_session(self):
        t = self.mira()
        self.assertEqual(self.call("/api/logout", {}, t)[0], 200)
        self.assertEqual(self.call("/api/ask", {"text": "Which gate?"}, t)[0], 401)

    def test_U13_body_limits(self):
        self.assertEqual(self.call("/api/login", raw=b"{not json")[0], 400)
        self.assertEqual(self.call("/api/login", raw=b"x" * 20000)[0], 413)

    def test_other_company_sees_its_own_data(self):                        # R-T4 through the app
        code, s = self.call("/api/login", {"login": "mira.sen@tamarind.example", "org": "ZZ"})
        code, r = self.call("/api/ask", {"text": "Which gate?", "at": "2026-12-14T09:00+05:30"}, s["token"])
        self.assertEqual(r["evidence"]["identity"]["alias"], "xf92f9e2d44e4")


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class LiveChanges(unittest.TestCase):
    """APP-SPEC v3: UA-8..UA-12 (walking time, alerts, simulated changes)."""

    def setUp(self):
        self.app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))
        self.s = self.app.sessions[self.app.login("mira.sen@tamarind.example", "TW")["token"]]

    def at(self, hhmm):
        return f"2026-12-14T{hhmm}+05:30"

    def test_UA8_move_with_time_to_walk(self):
        r = self.app.ask(self.s, "I'm at Gate 4. Where should I go?", self.at("08:53"))
        self.assertEqual((r["evidence"]["status"], r["evidence"]["arrive_by"]), ("move", "08:57"))
        self.assertIn("Walk there now", r["reply"])

    def test_UA9_change_at_0908_too_late(self):
        self.app.ask(self.s, "Which gate?", self.at("09:03"))                 # told Gate 7, so she is at Gate 7
        self.assertIsNone(self.app.status(self.s, self.at("09:03"))["alert"])
        self.app.change(self.s, self.at("09:08"), gate=4, confirm=True)
        a = self.app.status(self.s, self.at("09:08"))["alert"]
        self.assertEqual(a["kind"], "too_late"); self.assertIn("Gate 4", a["text"]); self.assertIn("Don't run", a["text"])
        self.assertIsNone(self.app.status(self.s, self.at("09:09"))["alert"])   # alerted once

    def test_UA10_change_at_0905_walk_now(self):
        self.app.ask(self.s, "Which gate?", self.at("09:05"))
        self.app.change(self.s, self.at("09:05"), gate=4, confirm=True)
        a = self.app.status(self.s, self.at("09:05"))["alert"]
        self.assertEqual(a["kind"], "move"); self.assertIn("arrive by 09:09", a["text"])

    def test_UA11_departed(self):
        self.app.ask(self.s, "Which gate?", self.at("09:05"))
        self.assertEqual(self.app.status(self.s, self.at("09:10"))["alert"]["kind"], "departed")

    def test_UA12_sheet_only_change_is_not_confirmed(self):
        self.app.ask(self.s, "Which gate?", self.at("09:05"))
        self.app.change(self.s, self.at("09:06"), gate=4, confirm=False)
        a = self.app.status(self.s, self.at("09:06"))["alert"]
        self.assertEqual(a["kind"], "changing"); self.assertNotIn("Gate 4", a["text"])

    def test_rescheduled_departure(self):
        self.app.ask(self.s, "Which gate?", self.at("09:05"))
        gate = self.app.status(self.s, self.at("09:05"))["evidence"]["gate"]
        self.app.change(self.s, self.at("09:06"), gate=gate, departure="09:25", confirm=True)
        a = self.app.status(self.s, self.at("09:06"))["alert"]
        self.assertEqual(a["kind"], "rescheduled"); self.assertIn("09:25", a["text"])

    def test_reset_drops_simulated_changes(self):
        self.app.change(self.s, self.at("09:05"), gate=4, confirm=True)
        self.app.load()
        self.assertFalse(any(k.startswith("sim") for k in self.app.engine.tables["dispatch"]))

    def test_graded_answers_untouched_by_simulation_after_reset(self):
        self.app.change(self.s, self.at("08:50"), gate=11, confirm=True); self.app.load()
        r = self.app.engine.answer({"id": "x", "org": "TW", "login": "mira.sen@tamarind.example", "at": self.at("08:53")})
        self.assertEqual(r["decision"]["gate"], 7)


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class ClockRewind(unittest.TestCase):
    """U-29: moving the clock backwards must not carry memory from a later time."""

    def test_no_false_alert_after_going_back(self):
        app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))
        s = app.sessions[app.login("mira.sen@tamarind.example", "TW")["token"]]
        T = lambda h: f"2026-12-14T{h}+05:30"
        app.ask(s, "Which gate?", T("09:07"))                         # told R003 Gate 12
        st = app.status(s, T("08:48"))
        self.assertTrue(st["rewound"]); self.assertEqual(st["alert"]["kind"], "current")   # fresh start, no false "moved" alert
        r = app.ask(s, "Which gate?", T("08:48"))
        self.assertEqual(r["evidence"]["status"], "confirmed")
        self.assertTrue(r["reply"].startswith("Route R017: go to Gate 4"))

    def test_forward_time_keeps_memory(self):
        app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))
        s = app.sessions[app.login("mira.sen@tamarind.example", "TW")["token"]]
        T = lambda h: f"2026-12-14T{h}+05:30"
        app.ask(s, "Which gate?", T("08:48"))                         # told Gate 4
        self.assertEqual(app.status(s, T("08:53"))["alert"]["kind"], "move")   # real change to Gate 7 -> walk alert


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class MissingRecordReason(unittest.TestCase):
    def test_reason_shown_for_missing_marshal(self):
        app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))
        s = app.sessions[app.login("mira.sen@tamarind.example", "TW")["token"]]
        ev = app.ask(s, "Which gate?", "2026-12-14T08:52+05:30")["evidence"]
        self.assertEqual(ev["marshal_why"], "none valid: last one (Gate 4) expired at 08:52; next one posted at 08:53")
        d = app.sessions[app.login("divya.joseph.ae2ea38@tamarind.example", "TW")["token"]]
        ev = app.ask(d, "Which gate?", "2026-12-14T09:06+05:30")["evidence"]
        self.assertTrue(ev["marshal_why"].startswith("none valid: last one (Gate 11) expired at"))


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class GateConfirmedAlerts(unittest.TestCase):
    """U-30, U-31, UA-13."""

    def setUp(self):
        self.app = App(PILOT, llm=lambda m, f: (None, "no key (test)"))
        self.T = lambda h: f"2026-12-14T{h}+05:30"

    def session(self, login):
        return self.app.sessions[self.app.login(login, "TW")["token"]]

    def test_UA13_tara_timeline(self):
        s = self.session("tara.rane.b3ddb34@tamarind.example")
        self.assertIn("still checking", self.app.ask(s, "Which gate for my bus?", self.T("08:52"))["reply"])
        alerts = {}
        for m in range(53, 71):
            h = f"0{8 + m // 60}:{m % 60:02d}"
            a = self.app.status(s, self.T(h))["alert"]
            if a:
                alerts[h] = a
        self.assertEqual(set(alerts), {"08:53", "09:04", "09:10"})
        self.assertEqual(alerts["08:53"]["kind"], "confirmed_now")
        self.assertIn("Gate 12", alerts["08:53"]["text"]); self.assertIn("head there by 09:06", alerts["08:53"]["text"])
        self.assertEqual(alerts["09:04"]["kind"], "move"); self.assertIn("Gate 7", alerts["09:04"]["text"])
        self.assertEqual(alerts["09:10"]["kind"], "departed")

    def test_first_check_posts_current_status(self):
        s = self.session("esha.bhat.7eddc04@tamarind.example")
        a = self.app.status(s, self.T("09:00"))["alert"]
        self.assertEqual(a["kind"], "current"); self.assertIn("Gate 2", a["text"])
        self.assertIsNone(self.app.status(s, self.T("09:01"))["alert"])

    def test_confirmed_too_late_to_be_sure(self):
        s = self.session("esha.bhat.7eddc04@tamarind.example")
        self.app.status(s, self.T("09:03"))                           # baseline: Gate 2 (rider assumed there)
        s["location"] = None                                          # rider's position unknown
        s["last"] = ("checking", None, "09:10", "R008")
        a = self.app.status(s, self.T("09:08"))["alert"]
        self.assertEqual(a["kind"], "confirmed_late"); self.assertIn("tell the boarding staff now", a["text"])
