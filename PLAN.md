# PLAN · how `SPEC.md` becomes code

## Design

```
folder/*.jsonl ──load──▶ Engine (indexes) ──answer(question)──▶ 4 groups
                              │  ▲
                 ingest(rec)──┘  └── cache + reverse dependency map
```

Indexes (all keyed after org is fixed — one engine per org partition via `(org, key)` tuples):

| Index | Key | Value | Serves |
|---|---|---|---|
| `staff` | (org, staff) | active | R-I1 |
| `alias_by_email` | (org, email.lower()) | list of rows with parsed start/end | R-I1, R-P2 |
| `tickets_by_to` | (org, to.lower()) | mails from the exact ticket sender, pre-parsed pass line (`n`, `trip`/Cancel, day), sent/received instants | R-P* |
| `dispatch` | (org, trip, day, kind) | rows sorted by (revision, at, id) | R-D* |
| `notes_by_owner` | (org, owner) | rows sorted by start | R-N* |

Answer pipeline (pure function of indexes + question):
1. identity → else all-null (R-I3)
2. passage: walk candidate addresses = every address that *ever* belonged to the staff (from alias rows of that staff), pull their ticket mails, filter by visibility, resolve recipient at `sent`, keep the max `(N, sent, id)`.
3. decision: only if trip; scan rows of the (org, trip, day, kind) lists newest-revision first, first eligible wins.
4. note: scan owner's notes newest first, first eligible wins.

Incremental updates (R-O3/R-O4): `ingest(table, rec)` upserts by id; computes a *dirty key* (address / staff / trip / owner) and evicts only cache entries whose recorded dependency set contains it (`dep_index: key → {qid}`).

## Tasks (spec → test → code order)

1. [x] SPEC.md
2. [x] `tests/test_spec.py` — synthetic mini-world fixtures, one test per R-/A- ID (written **before** the code; all red)
3. [x] `solve.py` — parsing + indexes + `answer`
4. [x] green unit tests
5. [x] run vs `check.py` at 1,000 → resolve Q-1/Q-2 (schema only) → PASS
6. [x] run at 10,000 → PASS; measure time + peak RSS (`/usr/bin/time -v`)
7. [x] naive baseline (`baseline.py`, linear scans per question) for the performance table
8. [x] incremental-update benchmark and property test (update ≡ full rerun)
9. [x] `--explain` for the Mira milestone (privacy test: forgotten note never printed)
10. [x] fill `SUBMISSION.md`, copy deliverables into the user's `Mira/` folder

11. [x] Review pass: Windows-safe bench (peak memory via GetProcessMemoryInfo), ASCII-safe output, `run_all.py`, test A-6 (Mira vs Robin), `DATA-MAP.html`

12. [x] Web app (APP-SPEC.md): app.py + web/index.html, tests/test_app.py
