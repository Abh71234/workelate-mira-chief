# Chief · Will Mira catch her bus?

Team Catalyst · Abhishek Agarwal · WorkElate challenge (shuttle track)

**Chief tells each rider their confirmed boarding gate from time-stamped evidence, and sends them to the transport desk instead of guessing when the evidence isn't solid.**

▶ **Demo video:** [demo/chief-demo.mp4](demo/chief-demo.mp4) (about 2 minutes)

## Results

| | 1,000 people | 10,000 people |
| --- | ---: | ---: |
| Checker score | **20.00 / 20** (1,113 / 1,113) | **20.00 / 20** (11,125 / 11,125) |
| Full run (load + answer + write) | 0.28 s, 42 MiB | 2.21 s, 302 MiB |
| Simple baseline, same rules | 9.14 s | 911.99 s |
| Time after one changed record | 5.7 ms | 20.7 ms |

Measured on a Lenovo laptop (AMD Ryzen 5 4600H, 8 GB RAM, Windows 10, Python 3.10.11). Details in [SUBMISSION.md](SUBMISSION.md).

## The problem in one minute

At 08:52 bus R017 moves from Gate 4 to Gate 7, and Mira's email still says Gate 4. Walking between gates takes 4 minutes, so a wrong answer means a missed bus. 29 people are called Mira Sen, email addresses change owners, emails arrive late and out of order, and there are look-alike senders, draft sheets and another company's data. Chief may only use what existed at the minute of the question.

**At 08:52** the new sheet says Gate 7, but the boarding marshal's old confirmation has just expired and the new one only arrives at 08:53, so Chief says *ask the transport desk*. **At 08:53** both agree: *go to Gate 7*.

## How it works

```
login + org + time ─▶ aliases (who owned this address then) ─▶ staff (active?)
                          └▶ ticket emails to that person's addresses (highest valid pass) ─▶ trip
                                   └▶ dispatch: best valid approved sheet + confirmed marshal ─▶ gate only if they agree
staff ─▶ notes (latest, not forgotten)
```

[DATA-MAP.html](DATA-MAP.html) shows this with one real question followed link by link.

- **`solve.py`** reads the five data files once into lookup tables, then answers every question in `questions.jsonl` with four groups: identity, passage, decision, note. Each answer remembers which records it used, so one changed record re-answers only the riders who depend on it, and a duplicate record changes nothing.
- **`app.py` + `web/index.html`** is the rider-facing app: sign in with a work email from the data, ask in English, Hindi, Hinglish or broken English, see a big gate sign and the evidence behind it, and get alerts without asking (gate confirmed, walk now, too late to walk, departed).
- **`assistant.py`** turns the rules' answer into a reply. **The rules decide; the AI only chooses the words.** With `GEMINI_API_KEY` in `.env`, Gemini 4 Hydrogen writes the reply in the rider's language from the approved facts only, and a guard throws away any reply containing a number the rules didn't approve. "Too late" and "departed" always use fixed wording.

## Run it

Python 3.9+ and the standard library only. Put these files in the participant kit's `Mira` folder (next to its `data` folder and `check.py`), then:

```sh
python solve.py data/1000/shuttle -o pilot.jsonl      # any folder with the six input files works
python check.py shuttle 1000 pilot.jsonl
python solve.py data/10000/shuttle -o rollout.jsonl
python check.py shuttle 10000 rollout.jsonl

python solve.py data/1000/shuttle --explain xea9e1cec7cb9   # evidence for one answer
python run_all.py                                           # tests + both sizes + checker
python app.py                                               # then open http://127.0.0.1:8000
```

Optional `.env` next to `app.py`:

```
GEMINI_API_KEY=...
GEMINI_MODEL=gemini-4-hydrogen
```

Without a key, the app uses fixed English and Hindi replies with the same gates.

## Built spec-first

[SPEC.md](SPEC.md) (rules R-\*, acceptance scenarios A-\*) → [PLAN.md](PLAN.md) → `tests/` (88 tests, written before the code) → `solve.py`. The app follows [APP-SPEC.md](APP-SPEC.md) (requirements U-\*, scenarios UA-\*).

```sh
python -m unittest discover -s tests -v
```

## Files

| File | What it is |
| --- | --- |
| `solve.py` | The graded engine and the one command |
| `assistant.py` | Reply wording, walking-time check, Gemini call and guard |
| `app.py`, `web/index.html` | The rider app (local web server and page) |
| `baseline.py`, `bench.py`, `bench_update.py` | Baseline, time and memory, one-update and duplicate benchmark |
| `pilot.jsonl`, `rollout.jsonl` | Outputs for both sizes |
| `SUBMISSION.md`, `DEMO.md` | Submission note and demo script |
| `SPEC.md`, `APP-SPEC.md`, `PLAN.md`, `tests/` | Spec, plan and tests |

The challenge's data files and checker are not included; they come with the WorkElate participant kit. All records in the data are fictional.
