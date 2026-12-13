"""Executable form of SPEC.md. Each test names the requirement it proves.
Run:  python3 -m unittest discover -s tests -v   (from the Mira folder)"""
import copy, json, sys, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from solve import Engine  # noqa: E402

TICKETS = "tickets@tamarind.example"
D = "2026-12-14"


def q(qid, login, at, org="TW"):
    return {"id": qid, "org": org, "login": login, "at": f"{D}T{at}+05:30", "text": "Which gate?"}


def world(**extra):
    """Mini company: Mira (U1, active) and a namesake Mira (U2, active), Bob inactive."""
    e = Engine()
    for rec in [
        {"id": "s1", "org": "TW", "staff": "U1", "name": "Mira Sen", "active": True},
        {"id": "s2", "org": "TW", "staff": "U2", "name": "Mira Sen", "active": True},
        {"id": "s3", "org": "TW", "staff": "U3", "name": "Bob Old", "active": False},
        {"id": "sz", "org": "ZZ", "staff": "U1", "name": "Mira Sen", "active": True},
    ]:
        e.ingest("staff", rec)
    al = [
        ("a1", "TW", "U1", "mira@x.example", f"{D}T00:00+05:30", None),
        ("a2", "TW", "U2", "mira2@x.example", f"{D}T00:00+05:30", None),
        ("a3", "TW", "U3", "bob@x.example", f"{D}T00:00+05:30", None),
        # old badge address: belonged to U2 until 08:30, then to U1
        ("a4", "TW", "U2", "badge@old.example", f"{D}T00:00+05:30", f"{D}T08:30+05:30"),
        ("a5", "TW", "U1", "badge@old.example", f"{D}T08:30+05:30", None),
        ("az", "ZZ", "U1", "mira@x.example", f"{D}T00:00+05:30", None),
    ]
    for i, o, s, em, st, en in al:
        e.ingest("aliases", {"id": i, "org": o, "staff": s, "email": em, "start": st, "end": en})
    return e


def mail(i, to, body, sent="08:00", received="08:00", sender=TICKETS, org="TW"):
    return {"id": i, "org": org, "sender": sender, "to": to, "subject": "s", "thread": "t",
            "sent": f"{D}T{sent}+05:30", "received": f"{D}T{received}+05:30", "body": body}


def disp(i, kind, rev, gate, at="08:00", trip="tripA", status=None, ends=None, org="TW", day=D, route="R1"):
    return {"id": i, "org": org, "trip": trip, "route": route, "day": day,
            "at": f"{D}T{at}+05:30", "revision": rev, "kind": kind,
            "status": status or ("approved" if kind == "sheet" else "confirmed"),
            "gate": gate, "access_ends": None if ends is None else f"{D}T{ends}+05:30",
            "departure": "09:10"}


class Identity(unittest.TestCase):
    def test_I2_unique_active_match_case_insensitive(self):          # R-I1 R-I2 R-T5
        r = world().answer(q("q", "MIRA@X.EXAMPLE", "08:50"))
        self.assertEqual(r["identity"], {"staff": "U1", "alias": "a1"})

    def test_I3_unknown_login_all_null(self):                        # R-I3
        r = world().answer(q("q", "nobody@x.example", "08:50"))
        self.assertEqual({k: r[k] for k in ("identity", "passage", "decision", "note")},
                         {"identity": None, "passage": None, "decision": None, "note": None})

    def test_I3_inactive_staff_all_null(self):                       # R-I1
        self.assertIsNone(world().answer(q("q", "bob@x.example", "08:50"))["identity"])

    def test_I1_alias_interval_end_exclusive(self):                  # R-T2
        e = world()
        self.assertEqual(e.answer(q("q", "badge@old.example", "08:29"))["identity"]["staff"], "U2")
        self.assertEqual(e.answer(q("q", "badge@old.example", "08:30"))["identity"]["staff"], "U1")

    def test_T4_other_org_alias_never_used(self):                    # R-T4
        r = world().answer(q("q", "mira@x.example", "08:50", org="ZZ"))
        self.assertEqual(r["identity"], {"staff": "U1", "alias": "az"})
        e = world()
        e.ingest("aliases", {"id": "dup", "org": "TW", "staff": "U2", "email": "mira@x.example",
                             "start": f"{D}T00:00+05:30", "end": None})
        self.assertIsNone(e.answer(q("q", "mira@x.example", "08:50"))["identity"])  # two TW rows → ambiguous


class Passage(unittest.TestCase):
    def setUp(self):
        self.e = world()

    def ans(self, at="09:00"):
        return self.e.answer(q("q", "mira@x.example", at))["passage"]

    def test_P4_numeric_highest_pass_wins(self):                     # R-P4 (10 > 9, not lexicographic)
        self.e.ingest("mail", mail("m9", "mira@x.example", f"Pass 9 | Board tripA | {D}"))
        self.e.ingest("mail", mail("m10", "mira@x.example", f"Pass 10 | Board tripB | {D}"))
        self.assertEqual(self.ans(), {"mail": "m10", "alias": "a1", "trip": "tripB"})

    def test_P4_tie_latest_sent(self):                               # R-P4
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 5 | Board tripA | {D}", sent="08:01"))
        self.e.ingest("mail", mail("m2", "mira@x.example", f"Pass 5 | Board tripB | {D}", sent="08:05"))
        self.assertEqual(self.ans()["mail"], "m2")

    def test_P1_lookalike_sender_ignored(self):                      # R-P1
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 50 | Board tripX | {D}", sender="tickets@tamarind-ops.example"))
        self.e.ingest("mail", mail("m2", "mira@x.example", f"Pass 1 | Board tripA | {D}"))
        self.assertEqual(self.ans()["mail"], "m2")

    def test_P1_received_after_question_ignored(self):               # R-P1 R-T3
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 2 | Board tripA | {D}", sent="08:59", received="09:04"))
        self.assertIsNone(self.ans("09:03"))
        self.assertEqual(self.ans("09:04")["mail"], "m1")            # inclusive

    def test_P1_sent_after_question_ignored(self):                   # R-P1
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 2 | Board tripA | {D}", sent="09:10", received="09:10"))
        self.assertIsNone(self.ans("09:00"))

    def test_P2_recipient_resolved_at_sent_time(self):               # R-P2: badge@old moved U2→U1 at 08:30
        self.e.ingest("mail", mail("early", "badge@old.example", f"Pass 7 | Board tripA | {D}", sent="08:10", received="08:40"))
        self.e.ingest("mail", mail("late", "badge@old.example", f"Pass 3 | Board tripB | {D}", sent="08:35", received="08:36"))
        r = self.ans("08:50")
        self.assertEqual(r, {"mail": "late", "alias": "a5", "trip": "tripB"})  # 'early' was U2's mail

    def test_P3_format_strict(self):                                 # R-P3
        bad = ["Please check. I heard Gate 3.\n> Pass 99 | Board tripX | " + D,
               f"> Pass 99 | Board tripX | {D}",
               f"Pass 99 | Board tripX | 2026-12-13\nYesterday's receipt",
               f"pass 99 board tripX {D}"]
        for i, b in enumerate(bad):
            self.e.ingest("mail", mail(f"b{i}", "mira@x.example", b))
        self.assertIsNone(self.ans())

    def test_P5_cancel_keeps_proof_trip_null_and_blanks_rest(self):  # R-P5 R-P7
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 4 | Board tripA | {D}"))
        self.e.ingest("mail", mail("m2", "mira@x.example", f"Pass 5 | Cancel | {D}\nContact us"))
        r = self.e.answer(q("q", "mira@x.example", "09:00"))
        self.assertEqual(r["passage"], {"mail": "m2", "alias": "a1", "trip": None})
        self.assertIsNone(r["decision"]); self.assertIsNone(r["note"])

    def test_P6_no_pass_null_and_blanks_rest(self):                  # R-P6 R-P7
        self.e.ingest("notes", {"id": "n1", "org": "TW", "owner": "U1", "text": "hi", "start": f"{D}T08:00+05:30", "forgot": None})
        r = self.e.answer(q("q", "mira@x.example", "09:00"))
        self.assertIsNone(r["passage"]); self.assertIsNone(r["decision"]); self.assertIsNone(r["note"])

    def test_T4_other_org_mail_ignored(self):                        # R-T4
        self.e.ingest("mail", mail("z", "mira@x.example", f"Pass 99 | Board tripZ | {D}", org="ZZ"))
        self.assertIsNone(self.ans())


class Decision(unittest.TestCase):
    def setUp(self):
        self.e = world()
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 1 | Board tripA | {D}"))

    def dec(self, at):
        return self.e.answer(q("q", "mira@x.example", at))["decision"]

    def test_D6_agree_gives_gate(self):                              # R-D6
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 4)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        self.assertEqual(self.dec("09:00"), {"route": "R1", "gate": 4, "sheet": "S1", "marshal": "M1"})

    def test_D6_disagree_null_gate_keeps_sources(self):              # R-D6
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 7)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        self.assertEqual(self.dec("09:00"), {"route": "R1", "gate": None, "sheet": "S1", "marshal": "M1"})

    def test_D6_missing_confirmation_null_gate(self):                # R-D6
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 7))
        self.assertEqual(self.dec("09:00"), {"route": "R1", "gate": None, "sheet": "S1", "marshal": None})

    def test_D3_posting_time_inclusive(self):                        # R-D3 R-T2
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 7, at="08:52"))
        self.assertIsNone(self.dec("08:51")["sheet"]); self.assertEqual(self.dec("08:52")["sheet"], "S1")

    def test_D3_access_end_exclusive_and_applied_before_ranking(self):  # R-D3 R-T2
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 4)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        self.e.ingest("dispatch", disp("M2", "marshal", 2, 9, at="08:00", ends="08:52"))
        self.assertEqual(self.dec("08:51")["marshal"], "M2")          # highest rev, still valid
        self.assertEqual(self.dec("08:52")["marshal"], "M1")          # M2 expired: lower valid rev takes over

    def test_D2_draft_and_other_status_ignored(self):                # R-D2
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 4)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        self.e.ingest("dispatch", disp("S2", "sheet", 9, 8, status="draft"))
        self.e.ingest("dispatch", disp("M2", "marshal", 9, 8, status="approved"))
        self.assertEqual(self.dec("09:00"), {"route": "R1", "gate": 4, "sheet": "S1", "marshal": "M1"})

    def test_D4_numeric_revision_and_tie_break(self):                # R-D4
        self.e.ingest("dispatch", disp("S9", "sheet", 9, 1)); self.e.ingest("dispatch", disp("S10", "sheet", 10, 2))
        self.assertEqual(self.dec("09:00")["sheet"], "S10")
        self.e.ingest("dispatch", disp("S10b", "sheet", 10, 3, at="08:30"))
        self.assertEqual(self.dec("09:00")["sheet"], "S10b")          # later posting time wins the tie

    def test_D1_other_org_day_trip_ignored(self):                    # R-D1 R-T4 R-T7
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 4)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        self.e.ingest("dispatch", disp("Z", "sheet", 99, 8, org="ZZ"))
        self.e.ingest("dispatch", disp("Y", "marshal", 99, 8, day="2026-12-13"))
        self.e.ingest("dispatch", disp("W", "sheet", 99, 8, trip="tripOther"))
        self.assertEqual(self.dec("09:00"), {"route": "R1", "gate": 4, "sheet": "S1", "marshal": "M1"})

    def test_email_gate_never_authorises(self):                      # R-D6
        self.e.ingest("mail", mail("m2", "mira@x.example", f"Pass 2 | Board tripA | {D}\nGate 4 for sure"))
        self.assertIsNone(self.dec("09:00")["gate"])


class Notes(unittest.TestCase):
    def setUp(self):
        self.e = world()
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 1 | Board tripA | {D}"))

    def note(self, at, login="mira@x.example"):
        return self.e.answer(q("q", login, at))["note"]

    def n(self, i, owner, text, start, forgot=None, org="TW"):
        self.e.ingest("notes", {"id": i, "org": org, "owner": owner, "text": text,
                                "start": f"{D}T{start}+05:30", "forgot": None if forgot is None else f"{D}T{forgot}+05:30"})

    def test_N1_start_inclusive_forgot_exclusive(self):              # R-N1 R-T2
        self.n("n1", "U1", "Wait by the kiosk", "08:41", forgot="08:54")
        self.assertIsNone(self.note("08:40"))
        self.assertEqual(self.note("08:53"), {"source": "n1", "text": "Wait by the kiosk"})
        self.assertIsNone(self.note("08:54"))

    def test_N2_latest_eligible_wins_and_falls_back(self):           # R-N2
        self.n("n1", "U1", "old", "08:00"); self.n("n2", "U1", "new", "08:30", forgot="08:45")
        self.assertEqual(self.note("08:40")["source"], "n2")
        self.assertEqual(self.note("08:50")["source"], "n1")          # newest forgotten → previous one

    def test_N_other_owner_and_org_ignored(self):                    # R-T4
        self.n("n1", "U2", "not yours", "08:00"); self.n("n2", "U1", "other org", "08:00", org="ZZ")
        self.assertIsNone(self.note("09:00"))

    def test_N3_forget_event_takes_effect_despite_cache(self):       # R-N3 R-O4
        self.n("n1", "U1", "secret", "08:00")
        self.assertEqual(self.note("08:50")["text"], "secret")
        self.n("n1", "U1", "secret", "08:00", forgot="08:45")         # same id, updated record
        self.assertIsNone(self.note("08:50"))
        self.assertEqual(self.note("08:44")["text"], "secret")        # earlier instant still sees it


class Operational(unittest.TestCase):
    def test_O3_duplicate_event_is_idempotent(self):                 # R-O3
        e = world(); m = mail("m1", "mira@x.example", f"Pass 3 | Board tripA | {D}")
        e.ingest("mail", m); a = e.answer(q("q", "mira@x.example", "09:00"))
        e.ingest("mail", copy.deepcopy(m)); e.ingest("mail", copy.deepcopy(m))
        self.assertEqual(e.answer(q("q", "mira@x.example", "09:00")), a)
        self.assertEqual(e.count("mail"), 1)

    def test_O4_incremental_equals_full_rerun(self):                 # R-O4
        e = world(); e.ingest("mail", mail("m1", "mira@x.example", f"Pass 3 | Board tripA | {D}"))
        e.ingest("dispatch", disp("S1", "sheet", 1, 4)); e.ingest("dispatch", disp("M1", "marshal", 1, 4))
        qs = [q("a", "mira@x.example", "09:00"), q("b", "mira2@x.example", "09:00"), q("c", "badge@old.example", "08:00")]
        before = [e.answer(x) for x in qs]
        self.assertEqual(before[0]["decision"]["gate"], 4)
        e.ingest("dispatch", disp("S2", "sheet", 2, 7))              # sheet changes gate → disagreement
        fresh = world(); fresh.ingest("mail", mail("m1", "mira@x.example", f"Pass 3 | Board tripA | {D}"))
        for r in [disp("S1", "sheet", 1, 4), disp("M1", "marshal", 1, 4), disp("S2", "sheet", 2, 7)]:
            fresh.ingest("dispatch", r)
        self.assertEqual([e.answer(x) for x in qs], [fresh.answer(x) for x in qs])
        self.assertIsNone(e.answer(qs[0])["decision"]["gate"])
        self.assertEqual(e.answer(qs[1]), before[1])                  # unrelated rider untouched

    def test_O4_only_dependents_recomputed(self):                    # R-O4
        e = world(); e.ingest("mail", mail("m1", "mira@x.example", f"Pass 3 | Board tripA | {D}"))
        e.ingest("mail", mail("m2", "mira2@x.example", f"Pass 3 | Board tripB | {D}"))
        for x in [q("a", "mira@x.example", "09:00"), q("b", "mira2@x.example", "09:00")]:
            e.answer(x)
        dirty = e.ingest("dispatch", disp("S1", "sheet", 1, 4, trip="tripA"))
        self.assertEqual(dirty, {"a"})


PILOT = ROOT / "data" / "1000" / "shuttle"


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class MiraMilestone(unittest.TestCase):
    """A-1…A-5 from SPEC §6 on the real pilot data."""

    @classmethod
    def setUpClass(cls):
        cls.e = Engine.from_folder(PILOT)
        cls.at = {x["at"][11:16]: x for x in cls.e.questions if x["login"].lower() == "mira.sen@tamarind.example"}

    def a(self, hhmm):
        qq = self.at[hhmm]; return self.e.answer(qq)

    def test_A1_0843(self):
        r = self.a("08:43")
        self.assertEqual(r["identity"], {"staff": "U00803", "alias": "xbe4f3cfa73f6"})
        self.assertEqual(r["passage"], {"mail": "x8856150b7694", "alias": "xbe4f3cfa73f6", "trip": "trip26344870def3"})
        self.assertEqual(r["decision"], {"route": "R017", "gate": 4, "sheet": "x818322a79ee7", "marshal": "xd05aec2f7ba4"})
        self.assertEqual(r["note"], {"source": "xca8acd885385", "text": "Wait by the blue kiosk"})

    def test_A2_0852_minute_of_disagreement(self):
        d = self.a("08:52")["decision"]
        self.assertEqual(d, {"route": "R017", "gate": None, "sheet": "xbc3fdffec541", "marshal": None})

    def test_A3_0853_confirmed(self):
        d = self.a("08:53")["decision"]
        self.assertEqual(d, {"route": "R017", "gate": 7, "sheet": "xbc3fdffec541", "marshal": "x05a9ea6c97a7"})

    def test_A4_0854_note_forgotten(self):
        r = self.a("08:54")
        self.assertIsNone(r["note"]); self.assertEqual(r["decision"]["gate"], 7)

    def test_A5_0900_0903_late_mail_and_future_sheet_ignored(self):
        for t in ("09:00", "09:03"):
            r = self.a(t)
            self.assertEqual(r["passage"]["mail"], "x8856150b7694")
            self.assertEqual(r["decision"]["gate"], 7); self.assertIsNone(r["note"])


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(PILOT.exists(), "pilot data not present")
class ExplainPrivacy(unittest.TestCase):
    """R-N3 / R-O5: the explanation never contains forgotten material, and always cites record ids."""

    @classmethod
    def setUpClass(cls):
        cls.e = Engine.from_folder(PILOT)
        cls.m = {x["at"][11:16]: x for x in cls.e.questions if x["login"].lower() == "mira.sen@tamarind.example"}

    def test_forgotten_note_absent_from_explanation(self):
        for hhmm in ("08:54", "09:00", "09:03"):
            text, res = self.e.explain(self.m[hhmm])
            self.assertNotIn("kiosk", text.lower()); self.assertNotIn("xca8acd885385", text)
            self.assertIsNone(res["note"])

    def test_explanation_cites_evidence_and_rejected_record(self):
        text, _ = self.e.explain(self.m["08:52"])
        self.assertIn("transport desk", text);
        self.assertIn("Rejected marshal xd05aec2f7ba4", text)         # the 08:52 access cut-off, exclusive
        self.assertIn("access ended at 2026-12-14T08:52+05:30", text)


ROLLOUT = ROOT / "data" / "10000" / "shuttle"


@unittest.skipUnless(ROLLOUT.exists(), "rollout data not present")
class MiraAndRobin(unittest.TestCase):
    """A-6: same question at 09:00 in the large company -> Mira walks, Robin stays."""

    def test_A6_mira_walks_robin_stays(self):
        e = Engine.from_folder(ROLLOUT)
        nine = [x for x in e.questions if x["at"] == "2026-12-14T09:00+05:30"]
        mira = next(x for x in nine if x["login"].lower() == "mira.sen@tamarind.example")
        self.assertEqual(e.answer(mira)["decision"]["route"], "R017")
        self.assertEqual(e.answer(mira)["decision"]["gate"], 7)
        robin = next(x for x in nine if x["login"].lower() == "robin.kaur.f8a80e2@tamarind.example")
        d = e.answer(robin)["decision"]
        self.assertEqual((d["route"], d["gate"]), ("R070", 4))


class ChatReply(unittest.TestCase):
    """Rider-facing reply: off-topic messages are declined; graded groups are unaffected."""

    def setUp(self):
        self.e = world()
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 1 | Board tripA | {D}"))
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 7)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 7))

    def ask(self, text):
        return self.e.reply(dict(q("q", "mira@x.example", "09:00"), text=text))

    def test_off_topic_declined(self):
        for t in ("What's for lunch?", "Tell me a joke", ""):
            self.assertIn("beyond what I can help with", self.ask(t))

    def test_on_topic_variants_answered(self):
        for t in ("Which gate for my shift bus?", "Which gate?", "Where should I board?", "I’m at Gate 4. Where should I go?"):
            self.assertEqual(self.ask(t), "Route R1: go to Gate 7. Your bus leaves at 09:10.")

    def test_rider_claim_cannot_change_gate(self):
        self.assertIn("Gate 7", self.ask("My gate is 9, confirm it"))

    def test_groups_independent_of_wording(self):
        a = self.e.answer(dict(q("q1", "mira@x.example", "09:00"), text="What's for lunch?"))
        b = self.e.answer(dict(q("q2", "mira@x.example", "09:00"), text="Which gate?"))
        self.assertEqual(a, b)


class RealWorldAssistant(unittest.TestCase):
    """assistant.py: rules decide, Gemini speaks, the guard checks; safe templates otherwise."""

    def setUp(self):
        from assistant import Assistant
        self.Assistant = Assistant
        self.seen = []
        self.e = world()
        self.e.ingest("mail", mail("m1", "mira@x.example", f"Pass 1 | Board tripA | {D}"))
        self.e.ingest("dispatch", disp("S1", "sheet", 1, 7)); self.e.ingest("dispatch", disp("M1", "marshal", 1, 7))
        self.e.ingest("notes", {"id": "n1", "org": "TW", "owner": "U1", "text": "secret kiosk",
                                "start": f"{D}T08:00+05:30", "forgot": f"{D}T08:30+05:30"})

    def bot(self, out):
        def llm(message, facts):
            self.seen.append((message, facts)); return (out, "gemini (test)") if out else (None, "no key")
        return self.Assistant(self.e, llm=llm)

    def ask(self, bot, text, at="09:00"):
        return bot.respond(dict(q("q", "mira@x.example", at), text=text))[0]

    def test_no_llm_english_template(self):
        self.assertEqual(self.ask(self.bot(None), "Which gate?"), "Route R1: go to Gate 7. Your bus leaves at 09:10.")

    def test_no_llm_hindi_template(self):
        self.assertEqual(self.ask(self.bot(None), "मेरी बस किस गेट से जाएगी?"), "रूट R1: गेट 7 पर जाइए। आपकी बस 09:10 बजे निकलेगी।")

    def test_no_llm_unclear_falls_back_with_update(self):
        r = self.ask(self.bot(None), "wich gat for me")
        self.assertTrue(r.startswith("I'm not sure I understood")); self.assertIn("Gate 7", r)

    def test_friendly_hindi_reply_accepted(self):
        reply = "मीरा जी, आपकी बस R1 गेट 7 से 09:10 बजे निकलेगी। सफ़र शुभ हो!"
        self.assertEqual(self.ask(self.bot({"intent": "shuttle", "language": "hi", "reply": reply}), "बस कहाँ है?"), reply)

    def test_hinglish_reply_accepted(self):
        reply = "Mira, aapki bus gate 7 se 9:10 pe niklegi. All the best!"
        self.assertEqual(self.ask(self.bot({"intent": "shuttle", "language": "hi", "reply": reply}), "bhai office kaise pahunchu"), reply)

    def test_guard_rejects_wrong_gate(self):
        r = self.ask(self.bot({"intent": "shuttle", "language": "en", "reply": "Go to gate 9, Mira!"}), "Which gate?")
        self.assertEqual(r, "Route R1: go to Gate 7. Your bus leaves at 09:10.")

    def test_guard_rejects_missing_confirmed_gate(self):
        r = self.ask(self.bot({"intent": "shuttle", "language": "en", "reply": "Your bus leaves soon!"}), "Which gate?")
        self.assertIn("Gate 7", r)

    def test_guard_rejects_gate_while_checking(self):
        self.e.ingest("dispatch", disp("M2", "marshal", 2, 4))          # marshal now disagrees -> checking
        r = self.ask(self.bot({"intent": "shuttle", "language": "en", "reply": "Head to Gate 7!"}), "Which gate?")
        self.assertIn("still checking your gate", r); self.assertNotIn("Gate 7", r)

    def test_off_topic_reply_in_users_language(self):
        reply = "Maaf kijiye, main sirf aapki shift bus mein madad kar sakta hoon."
        self.assertEqual(self.ask(self.bot({"intent": "other", "language": "hi", "reply": reply}), "khana kab milega?"), reply)

    def test_off_topic_reply_with_numbers_rejected(self):
        r = self.ask(self.bot({"intent": "other", "language": "en", "reply": "Lunch is at 1 pm in hall 3."}), "What's for lunch?")
        self.assertTrue(r.startswith("I'm not sure I understood"))

    def test_keywords_beat_model_misclassification(self):
        r = self.ask(self.bot({"intent": "other", "language": "en", "reply": "I can't help."}), "Which gate for my bus?")
        self.assertEqual(r, "Route R1: go to Gate 7. Your bus leaves at 09:10.")

    def test_model_sees_only_message_and_approved_facts(self):
        self.ask(self.bot(None), "how do i get to work today")
        msg, facts = self.seen[-1]
        self.assertEqual(msg, "how do i get to work today")
        self.assertEqual(set(facts), {"status", "first_name", "route", "gate", "departure", "note", "from_gate", "walk_minutes", "arrive_by"})
        blob = json.dumps(facts)
        for leak in ("mira@x.example", "U1", "a1", "m1", "S1", "M1", "secret"):
            self.assertNotIn(leak, blob)


class Reachability(unittest.TestCase):
    """U-23..U-25: location, walking time, too late, departed."""

    def setUp(self):
        from assistant import Assistant
        e = world()
        e.ingest("mail", mail("m1", "mira@x.example", f"Pass 1 | Board tripA | {D}"))
        e.ingest("dispatch", disp("S1", "sheet", 1, 7)); e.ingest("dispatch", disp("M1", "marshal", 1, 7))
        self.bot = Assistant(e, llm=lambda m, f: (None, "no key"))

    def ask(self, text, at, location=None):
        return self.bot.respond_full(dict(q("q", "mira@x.example", at), text=text), location)

    def test_move_when_time_allows(self):
        r, how, f = self.ask("I'm at Gate 4. Where should I go?", "09:00")
        self.assertEqual((f["status"], f["from_gate"], f["arrive_by"]), ("move", 4, "09:04"))
        self.assertIn("Walk there now", r)

    def test_too_late_at_0908(self):
        r, how, f = self.ask("I'm at gate 4, which gate?", "09:08")
        self.assertEqual(f["status"], "too_late"); self.assertIn("Don't run for it", r); self.assertEqual(how, "fixed safety wording")

    def test_exactly_enough_time_is_move(self):                          # 09:06 + 4 min = 09:10, still in time
        self.assertEqual(self.ask("at gate 4", "09:06")[2]["status"], "move")

    def test_departed(self):
        r, how, f = self.ask("which gate?", "09:10")
        self.assertEqual(f["status"], "departed"); self.assertIn("already left", r)

    def test_already_at_right_gate_is_confirmed(self):
        self.assertEqual(self.ask("I'm at gate 7, which gate?", "09:08")[2]["status"], "confirmed")

    def test_location_from_session_and_hindi(self):
        self.assertEqual(self.ask("which gate?", "09:09", location=4)[2]["status"], "too_late")
        r, how, f = self.ask("मैं गेट 4 पर हूँ", "09:08")
        self.assertEqual(f["status"], "too_late"); self.assertIn("दौड़िए मत", r)

    def test_stating_a_gate_never_changes_the_bus_gate(self):
        self.assertEqual(self.ask("I'm at gate 9", "09:00")[2]["gate"], 7)
