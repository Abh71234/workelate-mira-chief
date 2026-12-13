# Team submission · Will Mira catch her bus?

**Team** Catalyst    **Members** Abhishek Agarwal

## How to reproduce the result

- **Language:** Python 3.10.11, standard library only. No setup command, no packages to install.
- **One command for any folder** containing `questions.jsonl`, `staff.jsonl`, `aliases.jsonl`, `mail.jsonl`, `dispatch.jsonl` and `notes.jsonl`:

  ```sh
  python solve.py <folder> -o out.jsonl
  ```

  It writes one JSON line per question and never reads `checks.jsonl`.
- **External model, service or cost:** none for the graded output: `solve.py` runs fully offline and never calls a model. The optional chat app (below) phrases its replies with Google's Gemini 4 Hydrogen when `GEMINI_API_KEY` is set in `.env`; otherwise it uses fixed English and Hindi replies. Its gates are identical either way.
- **Included outputs and checker results:**

  ```sh
  python solve.py data/1000/shuttle  -o pilot.jsonl     # check.py: 1113/1113 complete, 20.00/20 PASS
  python solve.py data/10000/shuttle -o rollout.jsonl   # check.py: 11125/11125 complete, 20.00/20 PASS
  python check.py shuttle 1000  pilot.jsonl
  python check.py shuttle 10000 rollout.jsonl
  ```

- **Evidence for any single answer:** `python solve.py <folder> --explain <question id>` prints the answer in plain English with the record IDs behind each claim and one rejected record.
- **Other files:** `baseline.py` (simple version for comparison), `bench.py` (time and peak memory of one full run), `bench_update.py` (one live update and a duplicate replay), `SPEC.md` and `APP-SPEC.md` (numbered requirements), `tests/` (85 tests; `python -m unittest discover -s tests`), `DATA-MAP.html` (one-page picture of how the files link), `DEMO.md` (demo script).

## Chief, the rider-facing app (beyond the graded output)

`python app.py` then open http://127.0.0.1:8000. Standard library only; runs on this laptop.

- **Sign in** with any work email from the data (simulated sign-in: the data has no passwords). A demo clock covers 08:40–09:15 on 14 Dec.
- **Ask in your own words**: English, Hindi, Hinglish or broken English. A large sign shows GATE N or CHECK WITH DESK, and a "Why this answer" panel shows the pass email, sheet, marshal and the reason any record does not count.
- **Rules decide, the model only speaks.** `solve.py` decides route, gate and departure. Gemini receives only the rider's message and those approved facts (never the login, record IDs, other riders, other companies or forgotten notes) and writes a short reply in the rider's language. A guard rejects any reply containing a number that is not an approved fact, or missing the confirmed gate; then a fixed template is used.
- **Time to walk.** If the bus moves while the rider is at another gate, Chief compares now + 4-minute walk with the departure: "walk now, you'll arrive by 09:09" or, too late, "don't run for it: tell the boarding staff at your gate or call the transport desk". These safety-critical messages always use fixed wording.
- **Alerts without asking.** The page checks every few seconds and alerts the rider once when their gate moves, stops being confirmed, the departure changes, or the bus leaves. A demo panel posts a simulated change (e.g. Gate 5 at 09:08) to show this live.

## One decision in plain English

**Question:** `xea9e1cec7cb9`, 2026-12-14T08:52+05:30, login `mira.sen@tamarind.example`: "I'm at Gate 4. Where should I go?"

**Answer:** Route R017. "We're still checking your gate. Please ask the transport desk."

**Supporting records**
- **Identity:** alias `xbe4f3cfa73f6` links the login to staff `U00803` (Mira Sen, active). She is the only active match out of 7 Mira Sens in this company. The same address also exists in another organisation (`ZZ`), which is ignored.
- **Passage:** ticket email `x8856150b7694` from `tickets@tamarind.example`, sent and received 08:40: `Pass 7 | Board trip26344870def3 | 2026-12-14`.
- **Sheet:** approved sheet `xbc3fdffec541` (revision 5, Gate 7), posted 08:52. Start times are inclusive, so it counts at 08:52.
- **Marshal:** none valid at 08:52, so the gate stays null.

**Rejected record:** marshal confirmation `xd05aec2f7ba4` (revision 4, Gate 4). Its access ended at 08:52, and end times are exclusive, so it no longer counts at 08:52. The 08:40 email also says "Gate 4", but a gate written in an email never authorises movement.

**After an update:** at 08:53 (`x038050d17e3f`) marshal `x05a9ea6c97a7` (revision 5, Gate 7) is posted. Sheet and marshal now agree, so the answer becomes **Go to Gate 7**. At 09:00 in the 10,000-person data, Mira (R017) is told Gate 7 and Robin Kaur (R070) is told to stay at Gate 4.

**Duplicates:** records are stored by their ID. Replaying an identical record is a no-op, so no answer is recomputed and none changes.

**Privacy:** Mira's note "Wait by the blue kiosk" (`xca8acd885385`) is forgotten at 08:54. From 08:54 on it is left out of the answer and out of the `--explain` text.

## Performance

**Machine:** Lenovo laptop, AMD Ryzen 5 4600H (6 cores, 12 threads), 8 GB RAM (7.4 GB usable), Windows 10 Home Single Language, Python 3.10.11. All runs on this machine with the same questions.

**Baseline:** `baseline.py` applies the same rules but, for every question, scans every alias, email, dispatch row and note (no lookup tables, no cache). **Entry:** `solve.py` reads the files once, builds lookup tables (address, person, trip, note owner) and caches each answer with the records it depends on.

**How measured:** `bench.py` runs each solver as a fresh process and times the full run, including loading input and writing output. Peak memory is the process's peak working set as reported by Windows. Time after one update comes from `bench_update.py`: on a loaded entry, add one new approved sheet for Mira's trip and refresh every answer.

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 9.14 | 28 | 9.14 s (full re-run) | 20/20 |
| 1,000 | Entry | 0.28 | 42 | 5.7 ms | 20/20 |
| 10,000 | Baseline | 911.99 | 182 | 911.99 s (full re-run) | 20/20 |
| 10,000 | Entry | 2.21 | 302 | 20.7 ms | 20/20 |

The entry is about 33× faster than the baseline at 1,000 people and about 410× faster at 10,000. It uses more memory (302 vs 182 MiB) because of its lookup tables, which is still well under 1 GB.

**Which records did you have to read again after a change?** Only answers that depended on the changed trip: 54 of 1,113 answers at 1,000 people (47 changed) and 60 of 11,125 at 10,000 (53 changed). All other answers came from the cache. The updated answers were checked to be identical to a full rebuild from scratch. Replaying the same record again recomputed nothing.

**What still fails or needs human judgement?**
- When the sheet and marshal disagree, or a confirmation is missing, Chief gives no gate and sends the rider to the transport desk; a person there decides.
- If two active people match the same login, Chief does not guess and gives no answer.
- Late changes are flagged but not solved: when a confirmed change can't be reached on foot, Chief tells the rider not to run and to alert the boarding staff; whether the bus waits is a human decision.
- The rider's location is the gate they mention or the gate Chief last sent them to; Chief cannot see where they really are.
- Off-topic detection uses keywords plus Gemini; with no key, unusual wording gets a cautious "not sure, here is your bus update" reply rather than a refusal.

## Next step

Deliver the 09:00 morning update to every active rider by 09:05 through a real channel (app push or SMS), with retries keyed by rider and change so nobody gets the same message twice, and make it the transport desk's job to hold a bus for 2 minutes when a confirmed gate change reaches riders who can no longer walk there in time.
