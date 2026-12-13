# APP-SPEC · Chief web app

Status: v1 · Builds on `SPEC.md` (rules) and `assistant.py` (chat layer). Requirement IDs `U-*` are cited in `app.py` and proven in `tests/test_app.py`.

## 1. Goal

A rider opens a web page, signs in with their work email, and asks Chief about their shift bus in their own words (English, Hindi, broken English). Chief answers with the route, gate and departure, or tells them to ask the transport desk, and shows the evidence behind the answer.

## 2. Users and scope

| User | Can do |
| --- | --- |
| Rider (any employee with a login in the data) | Sign in, ask questions, see their own answer and its evidence, sign out |
| Demo presenter | Move the demo clock (the data only covers Mon 14 Dec 2026, 08:40–09:10) |

Out of scope: real passwords or SSO (the data has none), sending messages, changing any record.

## 3. Requirements

### Sign-in
- **U-1** Sign-in takes an email and a company (default `TW`). It succeeds if that address appears in `aliases` for that company at any time, case-insensitive. Otherwise: "We don't recognise this email for this company."
- **U-2** Sign-in is **simulated** (no password exists in the data) and the page says so. A real deployment would use the company's single sign-on.
- **U-3** A successful sign-in returns a random session token kept only in server memory. Every other API call needs it; without a valid token → HTTP 401.
- **U-4** Who the rider *is* is still decided per question by the rules (`SPEC.md` R-I*): signing in does not by itself prove identity at a given minute.

### Asking
- **U-5** `POST /api/ask {text, at}` returns Chief's reply from `assistant.py` (rules decide the gate; the LLM only classifies wording; safe fallback).
- **U-6** `at` must be an ISO time with offset on 2026-12-14; otherwise HTTP 400. The default demo time is 08:52.
- **U-7** The response also carries **evidence**: identity (staff, alias), pass email and pass number, trip and route, chosen sheet and marshal with their gates, the final gate, and how the message was understood (keywords / gemini / fallback).
- **U-8** Privacy: evidence and reply never include forgotten notes, other companies' data or future records (inherits R-N3, R-T3, R-T4). The rider only sees their own answer.

### Interface
- **U-9** One page, works offline from the laptop, readable on a phone width. Chat bubbles, a large gate sign ("GATE 7" or "CHECK WITH DESK"), and a collapsible "Why this answer" panel.
- **U-10** A demo clock (08:40–09:10, one-minute steps) and quick sample sign-ins (Mira Sen and other riders from the question file).
- **U-11** All server values are inserted as text, never as HTML (no script injection through messages or data).

### Server
- **U-12** `python app.py [FOLDER] [--port 8000]` serves on `127.0.0.1` only. Standard library only; Gemini used only if `GEMINI_API_KEY` is set.
- **U-13** Request bodies over 16 KB are rejected (HTTP 413). Malformed JSON → HTTP 400.
- **U-14** The engine is shared across requests behind a lock (thread-safe).
- **U-15** The graded `solve.py` output is unchanged by the app.

### Language and tone (v2)
- **U-16** Settings live in `.env` next to the app: `GEMINI_API_KEY` (left blank in the delivered file) and `GEMINI_MODEL` (default `gemini-4-hydrogen`). Real environment variables override the file. The key is never printed, logged or sent to the browser.
- **U-17** The rules decide first. Gemini receives only the rider's message and the approved facts (`status, first_name, route, gate, departure, note`): no login, record IDs, other riders, other companies or forgotten notes.
- **U-18** Gemini writes the reply in the rider's own language and style (Devanagari Hindi, Hinglish, English, broken English), warm and short; greetings and thanks get a short friendly reply; off-topic questions get a polite "only the shift bus" reply.
- **U-19** Guard: a model reply is used only if every number in it is an approved fact, a confirmed gate is mentioned, and off-topic or small-talk replies contain no numbers. Otherwise, or with no key, offline or an error, the fixed English/Hindi template is used.
- **U-20** If the keywords say the message is about the bus but the model says it is not, the bus answer wins.
- **U-21** The page shows whether replies come from Gemini or the fixed templates.

### Live changes, walking time and alerts (v3)
- **U-22** Walking time between gates comes from `.env` (`WALK_MINUTES`, default 4).
- **U-23** Rider location: the gate the rider states in the message ("I'm at Gate 4", "gate 4 pe hoon", "गेट 4 पर"), else the gate Chief last sent them to in this session. Stating a location never changes the bus's gate.
- **U-24** Reachability, for a confirmed gate G and departure D at time t, with walk W:
  - `t >= D` → **departed**: "your bus has already left, contact the transport desk".
  - rider at G, or location unknown → **confirmed**: go to / stay at Gate G.
  - rider at another gate and `t + W <= D` → **move**: walk now, arrive by `t + W`.
  - rider at another gate and `t + W > D` → **too_late**: do not walk; tell the boarding staff at your gate or call the transport desk now.
  - Unconfirmed gates stay **checking** (ask the transport desk), even close to departure.
- **U-25** `too_late` and `departed` always use the fixed English/Hindi wording (safety-critical), never model wording.
- **U-26** Alerts: the page asks `POST /api/status {at}` every few seconds and whenever the demo clock moves. It returns an alert once when the rider's situation changes from what Chief last told them: gate moved (`move` or `too_late`), gate no longer confirmed, departure time changed, or bus departed. Each change is alerted once.
- **U-27** Demo change: `POST /api/demo/change {gate, departure?, confirm, at}` adds a new approved sheet (and, if `confirm`, a matching confirmed marshal) for the signed-in rider's trip, posted at `at`, with the next revision numbers, in memory only and labelled simulated. `POST /api/demo/reset` reloads the original data.
- **U-30** The first status check of a conversation (after sign-in, a clock rewind or a data reset) posts the rider's current status in the chat, so later changes have a starting point.
- **U-31** A gate that becomes confirmed (after "check with the desk", or for a different bus) is alerted even when the rider's location is unknown: "your gate is now confirmed: Gate G, leaves at D, head there by D − walk". If that time has passed: "if you're not already at Gate G, there may not be time to walk there: tell the boarding staff now".
- **U-29** Memory of what Chief told a rider is stamped with its time. A question or status check for an earlier time discards it (no information from the "future" carries back). Moving the demo clock backwards, or resetting the data, starts a fresh conversation on the page.
- **U-28** The demo clock runs 08:40–09:15 and has a Play button (one minute every 2 seconds).

## 4. API

| Method | Path | Body | Returns |
| --- | --- | --- | --- |
| GET | `/` | — | the page |
| GET | `/api/samples` | — | `{samples:[{login,name,org}], date, default_at, model}` |
| POST | `/api/login` | `{login, org}` | `{token, login, org, name}` or 401 |
| POST | `/api/ask` | `{text, at}` + header `Authorization: Bearer <token>` | `{reply, how, evidence}` |
| POST | `/api/logout` | — + token | `{ok:true}` |
| POST | `/api/status` | `{at}` + token | `{facts, alert}` (`alert` is null or `{kind, text}`) |
| POST | `/api/demo/change` | `{gate, departure?, confirm, at}` + token | `{ok, sheet, marshal}` |
| POST | `/api/demo/reset` | — + token | `{ok}` |

## 5. Acceptance scenarios (pilot data)

| ID | Steps | Expected |
| --- | --- | --- |
| UA-1 | Sign in as `MIRA.SEN@tamarind.example`, ask "Which gate?" at 08:52 | "We're still checking your gate…", gate sign shows CHECK WITH DESK, evidence shows sheet `xbc3fdffec541` (Gate 7) and no marshal |
| UA-2 | Same at 08:53 | "Route R017: go to Gate 7. Your bus leaves at 09:10." |
| UA-3 | Same at 08:54 | No "blue kiosk" text anywhere in the response |
| UA-4 | Ask "What's for lunch?" with no API key | Safe fallback: "I'm not sure I understood…" plus the bus update |
| UA-5 | Sign in with an unknown email | 401, friendly message |
| UA-6 | Ask without a token | 401 |
| UA-7 | Ask with `at` = "tomorrow" | 400 |
| UA-8 | Mira at 08:53: "I'm at Gate 4. Where should I go?" | **move**: walk to Gate 7, arrive by 08:57, before 09:10 |
| UA-9 | Mira told Gate 7 at 09:00; a confirmed change to Gate 4 is posted at 09:08; status at 09:08 | alert **too_late**: Gate 4, no time to walk, tell the boarding staff |
| UA-10 | Same change posted at 09:05 | alert **move**: walk to Gate 4, arrive by 09:09 |
| UA-11 | Status at 09:10 | alert **departed** |
| UA-12 | Sheet-only change (no marshal) after Gate 7 was confirmed | alert: gate may be changing, ask the transport desk |
| UA-13 | Tara Rane asks at 08:52 (check with desk); checks every minute | 08:53 "gate now confirmed: Gate 12, head there by 09:06"; 09:04 new bus R017 "moved to Gate 7, walk now, arrive by 09:08"; 09:10 departed |
