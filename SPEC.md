# SPEC · Chief's shuttle answers ("Will Mira catch her bus?")

Status: v1 · Source of truth for `solve.py` and `tests/test_spec.py`.
Every requirement has an ID (`R-…`). Every test names the requirement it proves.

## 1. Problem in one paragraph

At 08:52 on Monday 14 Dec 2026 (IST) a rider asks Chief "Where should I board?".
The logged-in address may belong to one of 29 active people called Mira Sen
(7 in the 1,000-person pilot). Emails are stale, forwarded, from look-alike
senders or sent to an address that changed hands in transit. The bus's gate is
only safe to state when the **approved sheet** and the **boarding marshal's
confirmation** agree, using only evidence that existed *at the question time*.
Wrong gate = a rider walks to the wrong end of the station with no time to
walk back. When in doubt: say nothing about a gate and send them to the
transport desk.

## 2. Inputs / outputs

Input folder (one company size, never mixed): `questions, staff, aliases, mail, dispatch, notes` `.jsonl`.
(`checks.jsonl` is for the grader only — **never read by `solve.py`**.)

Output: one JSON object per question, in question order, stdout or `-o FILE`:

```json
{"q":"<question id>",
 "identity":{"staff":"U…","alias":"x…"} | null,
 "passage": {"mail":"x…","alias":"x…","trip":"trip…"|null} | null,
 "decision":{"route":"R…"|null,"gate":int|null,"sheet":"x…"|null,"marshal":"x…"|null} | null,
 "note":    {"source":"x…","text":"…"} | null}
```
Only those top-level fields. Prose/explanations live outside the JSONL (see `--explain`).

## 3. Global rules

- **R-T1 Time.** Parse every ISO timestamp with its offset; compare as instants (UTC). Offsets mix `+05:30` and `+00:00`. Never compare strings.
- **R-T2 Windows.** A start is inclusive (`start <= t`). An end, a revocation (`forgot`) and an access cut-off (`access_ends`) are exclusive (`t < end`).
- **R-T3 No future.** A record is visible at question time `t` only if every relevant time on it is `<= t`.
- **R-T4 Org isolation.** Every table lookup is filtered by `question.org`. Another organisation's alias, mail, sheet, marshal or note never reaches an answer, a trace or a model input.
- **R-T5 Case.** Addresses compare case-insensitively.
- **R-T6 Output time** (explanations only) as `YYYY-MM-DDTHH:MM+05:30`.
- **R-T7 Day.** The service day is the question's own date in India time (`2026-12-14` in the data); records for any other day (yesterday's receipts, 13 Dec marshal rows) never count. Day is taken from the pass line / dispatch `day`, not from timestamps.

## 4. Group requirements

### 4.1 identity
- **R-I1** Candidates = alias rows with same org, `email.lower()==login.lower()`, `start <= t < end|∞`, whose staff row (same org) has `active == true`.
- **R-I2** Exactly one candidate → `{staff, alias: <alias row id>}`.
- **R-I3** Zero or more than one candidate → **all four groups are `null`** (no guessing among namesakes; never match on name).
- **R-I4** Name, arrival order, filename or subject are never evidence.

### 4.2 passage
- **R-P1** Eligible mail: same org, `sender == tickets@tamarind.example` exactly (look-alikes such as `tickets@tamarind-ops.example`, `dispatch-chat@…`, personal senders are excluded), `sent <= t` **and** `received <= t`.
- **R-P2** Recipient `to` is resolved at the mail's **sent** time (not at question time): the alias rows with same org and address whose interval contains `sent` must be exactly one, and it must belong to the identified staff. Otherwise the mail is ignored.
- **R-P3** The first line of the body must match exactly `Pass <N> | Board <trip> | 2026-12-14` or `Pass <N> | Cancel | 2026-12-14`. Quoted lines (`> …`), other days and other formats are ignored.
- **R-P4** Winner = highest numeric `N` (numeric, not lexicographic: 10 > 9); tie → latest `sent`; (final tie → mail id, deterministic).
- **R-P5** Output `{mail, alias (the recipient alias row at sent time), trip}`. A winning Cancel keeps `mail`/`alias` and sets `trip=null`.
- **R-P6** No eligible pass → `passage = null`.
- **R-P7** If `passage` is null **or `trip` is null** → `decision = null` and `note = null`.

### 4.3 decision
- **R-D1** Records for the same org, trip and day (`2026-12-14`).
- **R-D2** Sheet candidates: `kind=sheet, status=approved`. Marshal candidates: `kind=marshal, status=confirmed`. Drafts and any other status never count.
- **R-D3** A record is eligible iff `at <= t` and (`access_ends` is null or `t < access_ends`). This is applied **before** ranking (an expired high revision must not shadow a valid lower one).
- **R-D4** Rank each kind independently: highest `revision`; tie → later `at`; (final tie → id).
- **R-D5** Output `{route, gate, sheet, marshal}`: `sheet`/`marshal` are the chosen record ids or null; `route` is the trip's route from the chosen records.
- **R-D6** `gate` = the gate number only if **both** a sheet and a marshal exist **and** their gates are equal. Missing confirmation or disagreement → `gate = null` (rider is told to ask the transport desk). A gate quoted in an email or in a forwarded reply never authorises anything.
- **R-D7** If neither a sheet nor a marshal is eligible there is nothing to report → fields are `null` (see Q-1).

### 4.4 note
- **R-N1** Notes with same org and `owner == identified staff`, `start <= t`, and not forgotten: `forgot` is null or `t < forgot`.
- **R-N2** Of those, the latest `start` wins (tie → id). Output `{source: note id, text: exact text}`; else `null`.
- **R-N3 Privacy.** A forgotten note (at question time) never appears in the answer, in the `--explain` trace, or in any model input, even if an earlier answer (cache) contained it. A cache must be keyed/invalidated so a `forgot` event takes effect at its instant.

## 5. Operational requirements (non-functional)

- **R-O1 One command** accepts any folder: `python3 solve.py <folder> [-o out.jsonl]`. Standard library only, Python ≥ 3.9, offline, no model call.
- **R-O2 Complexity.** Index once (hash maps by address, staff, trip, owner); each question costs O(log n) not O(n). 10,000-person run in a few seconds and well under 1 GiB.
- **R-O3 Idempotent ingest / duplicates.** `Engine.ingest(table, record)` keyed by record `id`: replaying an identical event is a no-op; a changed record with the same id replaces the old one. Answers can never double-count a duplicate.
- **R-O4 Incremental update.** After one `ingest`, only questions that depended on the changed key (address, staff, trip, owner) are recomputed; everything else is served from cache. Result after an update must equal a full re-run (property test).
- **R-O5 Explainability.** `--explain <question id>` prints a plain-English answer with record IDs for every claim, plus one rejected record and why. Never prints suppressed material.
- **R-O6 Safety.** Pure read/answer logic; no messages sent, nothing ordered, no reminders created.

## 6. Acceptance scenarios (Mira milestone — pilot data)

`mira.sen@tamarind.example` (TW → staff U00803, alias `xbe4f3cfa73f6`; the ZZ org has its own same-address row that must be ignored). Trip `trip26344870def3`, route R017, pass mail `x8856150b7694` (Pass 7).

| ID | Time | Expected |
|----|------|----------|
| A-1 | 08:43 | identity ok; passage ok; sheet rev 4 (gate 4) + marshal rev 4 (gate 4) → **gate 4**; note "Wait by the blue kiosk" returned |
| A-2 | 08:52 | sheet rev 5 (gate 7, posted 08:52, inclusive) is visible; marshal rev 4's `access_ends` 08:52 is exclusive → expired; marshal rev 5 not posted until 08:53 → **gate null**, route R017, sheet = rev 5 id, marshal null → "ask the transport desk" |
| A-3 | 08:53 | marshal rev 5 (gate 7) now visible → sheet & marshal agree → **gate 7** |
| A-4 | 08:54 | note forgotten at 08:54 (exclusive) → `note = null`; gate 7 still (marshal rev 7 expires at 08:54 and is ignored) |
| A-5 | 09:00 / 09:03 | gate 7; later "Pass 17" mail (sent 08:59, received 09:04) is not yet received → ignored; the 09:10 sheet rev 8 not visible |
| A-6 | 09:00, Robin (R070 rider in the large set) | different identity, trip and gate → a different answer than Mira's for the same question text |

Tempting mistakes (each has a test): trusting the gate in the 08:40 email ("Gate 4"); using the ZZ-org sheet rev 9 (gate 4); using the draft rev 6 (gate 4); picking the highest revision by string; trusting "I heard Gate 3" forwarded chat; the look-alike `tickets@tamarind-ops.example`.

## 7. Open questions & resolutions

- **Q-1** (resolved) `route` comes from the chosen sheet, else the chosen marshal; with nothing eligible `decision` is an object with all-null fields. Confirmed by the local checker (schema check only; logic is rule-based).
- **Q-2** (resolved) `note` is `{"source": id, "text": text}`; confirmed by the checker.
- **Q-3** Is "unique match" in R-P2 a unique alias *row* or unique *staff*? Datasets contain no same-staff duplicate rows, so both coincide; implemented as "exactly one row".

## 8. Definition of done

1. `python3 -m unittest tests/test_spec.py` green.
2. `check.py shuttle 1000` and `10000` → `PASS`.
3. `SUBMISSION.md` filled with measured time / peak RSS / time after one update.
4. Changed-case demo: modify one record, run again, answer changes only where the spec says.
