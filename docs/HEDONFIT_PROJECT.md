# Hedonfit voice assistant: whole project

This file explains the complete Hedonfit project so another AI agent or developer can understand it, run it, debug it and extend it. It covers the phone agents, the dashboard, browser test calls, the database, the background calling and how everything is run.

For the full text of the three agent prompts, their tools and variables, see the companion file `HEDONFIT_AGENTS.md`. This file summarises them but does not repeat the prompts.

Last checked against the running code: 2026-12-18. Project folder: `Google-Livekit_repo`.

---

## 1. What the project does

Hedonfit is a bespoke menswear tailoring house in Ahmedabad. The project gives it an AI receptionist called **Preshita** who talks to clients on the phone in Gujarati, Hindi or English, and a **dashboard** where the studio team sees and manages everything she does.

Preshita can:
- answer questions (prices, delivery time, what happens at an appointment, address) using only approved facts,
- book, move and cancel appointments against the studio's real opening hours,
- save a "pending" appointment (date only) when the client is unsure about the time,
- treat clients with a budget below fifty thousand rupees differently (the studio team confirms their time; no automatic call),
- phone clients back with a reminder, or to fix a pending time,
- transfer the call to a human receptionist.

There are three agents: **main**, **reminder**, **confirmation**. They are described in `HEDONFIT_AGENTS.md`.

Three ways a call can happen:
1. **Incoming phone call** from a client (through the Vobiz phone line, routed by LiveKit). Main agent.
2. **Outgoing phone call** placed by the system (a dashboard "Call now", or an automatic reminder or confirmation call). Needs Vobiz.
3. **Browser test call**: talk to the agent through the dashboard using the laptop microphone. No phone line needed. Used for testing while Vobiz is not set up.

---

## 2. Architecture

```
 Client phone ──Vobiz SIP──► LiveKit Cloud ◄──── Browser (dashboard "Test Call")
                                  │  (room + audio)
                                  ▼
                       Agent worker  (python agent.py)
                       Gemini Live voice model + Preshita prompt + tools
                                  │ reads/writes
                                  ▼
                       Supabase (Postgres + private storage bucket)
                                  ▲
                                  │ reads/writes
 Dashboard website ──HTTP──► Dashboard API (FastAPI, hedonfit/api.py)
 (Next.js, port 3000)        also starts automatic reminder/confirmation calls
```

Four separate programs, all must be running for the full system:

| Program | Command | Port | Role |
|---|---|---|---|
| Agent worker | `python agent.py dev` (or `start` in production) | none (talks out to LiveKit) | Joins a LiveKit room when dispatched and runs the call. |
| Dashboard API | `uvicorn hedonfit.api:app --port 8000` | 8000 | Backend for the dashboard; creates browser-call tokens; dials scheduled calls. |
| Dashboard website | `cd frontend; npm run dev` (dev) or `npm run build` (static site in `frontend/out`) | 3000 | The team's web dashboard. |
| Supabase | hosted | n/a | Database and recordings. |

External services: **LiveKit Cloud** (rooms, SIP, agent dispatch), **Google Gemini** (the live voice model, plus a text model for call summaries), **Vobiz** (Indian SIP phone provider), **Supabase** (database, storage).

The worker and the API never talk to each other directly. They only share the Supabase database and LiveKit. The API starts a call by asking LiveKit to "dispatch" the worker with a small JSON metadata message.

---

## 3. Folder map

Hedonfit code (new):

```
hedonfit/
  config.py      StudioConfig (open/close/break/days/slot length/capacity/call times) + IST clock helpers
  store.py       Storage layer: SupabaseStore (real), MemoryStore (tests); LIVE statuses; SlotTaken error
  desk.py        ALL booking rules and the text the tools return (slots, book, pending, reschedule,
                 reminders, cancel, status changes, which calls are due). No voice code in here.
  tools.py       The LiveKit function tools each agent can call; wraps Desk; enforces "own number only"
  prompting.py   Loads prompt + greeting files, fills {{variables}}, adds the end_call note
  prompts/       main.txt, reminder.txt, confirm.txt and *_greeting.txt (the agent prompts)
  call.py        Runs one call end to end (dial or wait, session, recording, transcript, summary, save)
  recording.py   Records both sides to an .ogg file and stores it in Supabase Storage
  dispatch.py    Asks LiveKit to start a call; creates browser-call tokens
  outbound.py    Background job: finds reminder/confirmation calls that are due and dispatches them
  api.py         Dashboard backend (FastAPI), password protected
  schema.sql     Database tables (run once in the Supabase SQL editor; safe to re-run)
frontend/        Dashboard website (Next.js 14 static export, plain JavaScript, one CSS file)
  app/page.js    Sign-in, menu, counts, Appointments, Booking, Studio Settings
  app/calls.js   Call History;  app/panel.js  side panel + call details/transcript/audio
  app/contacts.js  Contacts + Call Scheduling;  app/receptionist.js  Receptionist
  app/testcall.js  Test Call tab and the live browser call window (livekit-client)
  app/api.js     all requests to the backend;  app/text.js  labels;  app/use.js  data loading helper
setup_inbound.py One-time script: creates the LiveKit inbound trunk and dispatch rule for incoming calls
tests/test_hedonfit.py   15 automated tests (booking rules, settings, API, prompts, tools)
docs/            these documents
```

Older generic project that Hedonfit was added into (not part of Hedonfit; leave alone unless asked):
`agent.py` (worker entry, generic outbound caller; contains a small hook that sends Hedonfit calls to `hedonfit/call.py`), `server.py` + `ui/index.html` + `dashboard/` (an older generic outbound-calling dashboard with its own endpoints, no password), `db.py`, `tools.py`, `prompts.py`, `supabase_schema.sql`, `make_call.py`, `setup_trunk.py`, `create_trunk.py`, `list_trunks.py`, `start.sh`, `Dockerfile`, `docker-compose.yml`.

How the hook works: `agent.py` reads the job metadata. If it contains `"agent": "hedonfit_main" | "hedonfit_reminder" | "hedonfit_confirm"`, it calls `hedonfit.call.handle(...)` and returns. Anything else runs the old generic caller.

---

## 4. How a call runs (hedonfit/call.py)

Job metadata (JSON) decides what kind of call it is:

| Metadata | Meaning |
|---|---|
| `agent` | `hedonfit_main`, `hedonfit_reminder` or `hedonfit_confirm` |
| `phone_number` | Outgoing phone call: the number to dial (`+91...`). In a browser call it is the pretend caller number. |
| `browser: true` | Browser test call: no dialing, no SIP. |
| `booking_id` | For reminder/confirmation calls: the appointment they are about. |
| `lead_name`, `message` | Optional: a name, and an optional opening message replacing the greeting. |

Steps:
1. Connect to the LiveKit room. Load studio settings from the database.
2. **Outgoing phone call:** dial through the Vobiz trunk (`OUTBOUND_TRUNK_ID`) and wait until the client answers. The AI is started only after answer, otherwise the voice model times out while ringing. If dialing fails, the reminder/confirmation is marked "missed".
   **Incoming or browser call:** wait up to 60 seconds for the caller to join. The caller's number comes from the SIP caller id (`sip.phoneNumber`), or from the pretend number in a browser test.
3. Build the variables (`user_name`/`user_phone`, or the appointment details), load the prompt, create the Gemini Live session with the tools.
4. Start recording both sides.
5. Speak the greeting exactly, then converse. The call ends when the client leaves, when the agent uses `end_call`, or after 30 minutes.
6. After the call (shutdown callback): the transcript is turned into a summary and a low-budget amount by a Gemini text model, the recording is uploaded, and one row is saved in `hedonfit_calls`. The caller's number and name are added to Contacts if new.

Voice model settings: `GEMINI_MODEL` (default `gemini-3.1-flash-live-preview`), `GEMINI_TTS_VOICE` (default `Aoede`). The silence detection waits 800 ms for Hedonfit calls. Session resumption and context compression are enabled to avoid mid-call freezes. The model never keeps its own memory between calls.

Transfers: in a phone call the tool asks LiveKit to transfer the SIP leg to the receptionist number. In a browser test nothing is transferred.

---

## 5. Studio rules (set on the dashboard, not in code)

Stored as one JSON value in `hedonfit_settings` under key `studio`. Until something is saved, **placeholder defaults** apply (they are not Hedonfit's real timings):

| Setting | Default | Meaning |
|---|---|---|
| open / close | 11:00 / 20:00 | An appointment must start at or after open and end by close. |
| slot_minutes | 60 | Appointment length. Only start times on this grid are valid. |
| capacity | 1 | Clients per time slot (number of "seats"). |
| break_start / break_end | 14:00 / 15:00 | No appointments overlapping the break. Both empty = no break. |
| days | Monday to Saturday | Open weekdays (0 = Monday). |
| pending_call_time | 10:00 | When the confirmation agent calls clients whose time is pending. |
| reminder_time | 10:00 | Default reminder time when a client asks for a reminder without a time. |
| retry_minutes | 60 | Wait before retrying a missed confirmation call (1 to 720). One retry, same day. |

Every booking path (voice agent, manual dashboard booking, reschedule, status change) uses the same rules in `desk.py`. Settings apply to calls started after saving.

Slot safety: each appointment takes a "seat" in a (date, time). A database unique index on (date, time, seat) for statuses booked/confirmed/visited makes double booking impossible even if two calls try at the same moment; the code tries the next seat up to `capacity`, then reports "already booked".

---

## 6. Database (Supabase)

Created by `hedonfit/schema.sql` (run in the Supabase SQL editor; safe to re-run). The tables have row-level security on and no public access; only the backend's service key is used.

**hedonfit_appointments**: `id` (also called booking_id), `client_name`, `phone` (ten digits), `date`, `time` (null = pending), `occasion`, `budget` (rupees, only when below 50000), `status`, `seat`, `notes`, `source` (`voice_agent` or `dashboard`), `call_type` (`inbound`, `outbound`, `browser`, `manual`), `cancelled_by` (`client` or `team`), `hidden`, `reminder_state`, `reminder_time`, `reminder_at`, `confirm_state`, `confirm_tries`, `confirm_at`, `created_at` (UTC).
- Statuses: `booked`, `confirmed`, `visited`, `cancelled`, `no_show`, `pending`, `needs_followup`. Only booked, confirmed and visited occupy a slot.
- `reminder_state`: empty, `set`, `requested` (call being placed), `done`, `missed`, `not_possible`.
- `confirm_state`: empty, `requested`, `done`, `missed`.

**hedonfit_calls**: `id`, `agent` (main/reminder/confirm), `direction` (inbound/outbound/browser), `phone`, `name`, `start_at`, `end_at` (UTC), `duration`, `summary`, `low_budget`, `transcript` (JSON list of role/content), `recording_path`, `booked_ids`, `appointment_id`, `transferred`, `hidden`.

**hedonfit_contacts**: `id`, `name`, `phone` (unique).

**hedonfit_settings**: `key`, `value` (JSON). Keys: `studio`, `receptionist` (`{name, phone}`).

**Storage bucket** `hedonfit-recordings` (private): one `.ogg` per call. The dashboard fetches audio through the API; there is no public link.

Deleting a call or contact from the dashboard: contacts are deleted; calls are only **hidden**, together with the appointments booked in that call. Nothing is erased and the dashboard has no screen to bring them back.

---

## 7. Automatic reminder and confirmation calls (hedonfit/outbound.py)

Runs inside the dashboard API process, once a minute, **only if** `HEDONFIT_OUTBOUND_CALLS=true` and `OUTBOUND_TRUNK_ID` is set (needs Vobiz). A due call is first "claimed" in the database (so it is never dialed twice), then dispatched to the worker.

A **reminder call** is due when: status booked/confirmed, `reminder_state = set`, the appointment is today, and now is at or after `reminder_time` and before the appointment time.

A **confirmation call** is due when: status pending, **no budget recorded** (low-budget clients are excluded on purpose), not yet done, the appointment is today, now is at or after `pending_call_time` and before closing time, and the appointment was not created today (or was created on the dashboard). If the call is missed, it is retried once after `retry_minutes` (maximum two tries).

Call results: answered sets the state to `done`; a failed dial or no answer sets `missed`. A reminder stuck in `requested` for over ten minutes shows as "status unknown" on the dashboard.

---

## 8. The dashboard

A website for the studio team. Sign in with one shared password (`DASHBOARD_PASSWORD` in `.env`), sent as header `X-Dashboard-Password` and kept in the browser session only. Light theme: cream background, maroon and sage accents.

Top of every tab: six counts (Today, Upcoming, Total, Booked by Preshita (AI), Cancelled, No-shows) and a "Bookings by occasion" bar chart. Refreshes every 10 seconds.

Tabs:
- **Appointments**: filters (date, status, name/phone search); table with date, time (or "Pending" plus when a confirmation call is due), type (inbound/outbound/browser test/manually), client (red flag with amount for low budget), phone, occasion, notes, reminder state with an editable time, status dropdown (saves immediately), and actions Reschedule, Note, and **Call now (test)** (only in test mode; plays that appointment's reminder or confirmation call in the browser). Clicking a row opens a side panel with the appointment and its calls.
- **Test Call**: talk to the main agent from the browser. Optional pretend caller name and number (the number decides whether the agent "knows" the caller and finds their bookings).
- **Call Scheduling**: place a real phone call now (name, number, optional opening message). Needs Vobiz; otherwise it says so.
- **Contacts**: add, edit, delete, search, "Call". Numbers from bookings and calls are added automatically; an existing name is never overwritten.
- **Receptionist**: name and number the agent transfers to (used for all call types).
- **Call History**: last 30 days, 20 per page, refreshes every minute, "Low budget" filter, delete (hides). Click a call for summary, audio player and download, and transcript as chat bubbles.
- **Booking**: add an appointment by hand (same rules as the agent).
- **Studio Settings**: all the settings in section 5, with an "i" help on each, open-day tick boxes, and "Clear break time".

### Browser test call
Clicking Start call in Test Call (or Call now (test) on an appointment) asks the API for a call. The API creates a LiveKit room, dispatches the agent worker into it with `browser: true`, and returns a LiveKit URL plus a short-lived token. The page joins the room with the microphone (`livekit-client`), plays Preshita's audio and shows live captions. Hang up (or closing the window) ends the call. The call is saved to Call History like any other, marked "browser test", and any bookings it makes are real entries. The agent worker must be running, and the page needs microphone permission.

### Dashboard API (all require the password header)
```
GET    /api/stats
GET    /api/appointments?date=&status=&q=         POST /api/appointments
PATCH  /api/appointments/{id}/status | /reschedule | /notes | /reminder-time
GET    /api/appointments/{id}/calls
GET    /api/contacts   POST /api/contacts   PUT|DELETE /api/contacts/{id}
GET|PUT|DELETE /api/receptionist
GET|PUT /api/settings
GET    /api/calls      DELETE /api/calls?id=      (hides)
GET    /api/calls/transcript?id=      GET /api/calls/recording?id=   (audio/ogg)
POST   /api/call                      real phone call (needs Vobiz)
POST   /api/browser-call              browser test call (test mode only)
POST   /api/scheduled-calls/{id}/run  browser test of a reminder/confirmation (test mode only)
```
Errors are returned as `{"detail": "message"}` and shown on screen. Times on screen are India time.

---

## 9. Setup and running

1. **Python environment**: `.venv` already exists in the project (`pip install -r requirements.txt` to rebuild). Frontend: `cd frontend; npm install`.
2. **Database**: run `hedonfit/schema.sql` in the Supabase SQL editor.
3. **`.env`** (copy `.env.example`). Needed: `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET`, `GOOGLE_API_KEY`, `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `DASHBOARD_PASSWORD`. Optional or later: `OUTBOUND_TRUNK_ID`, `VOBIZ_*`, `GEMINI_MODEL`, `GEMINI_TTS_VOICE`, `HEDONFIT_TEST_MODE` (default true), `HEDONFIT_OUTBOUND_CALLS` (default false), `HEDONFIT_INBOUND_NUMBER`, `HEDONFIT_RECEPTIONIST_NUMBER` (fallback only), `HEDONFIT_SUMMARY_MODEL` (default `gemini-3.5-flash`), `AGENT_NAME` (default `outbound-caller`), `NEXT_PUBLIC_API_URL` (frontend, default `http://localhost:8000`, needs a rebuild when changed). Studio hours are NOT in `.env`.
4. **Run** (three terminals in the project folder):
   - `.venv\Scripts\python agent.py dev`
   - `.venv\Scripts\python -m uvicorn hedonfit.api:app --port 8000`
   - `cd frontend` then `npm run dev`, open http://localhost:3000
5. **Incoming phone calls** (when Vobiz is ready): `python setup_inbound.py` creates the LiveKit inbound trunk and a dispatch rule that starts `hedonfit_main` for each call; then point the Vobiz number at the LiveKit SIP address.
6. **Automatic calls**: set `HEDONFIT_OUTBOUND_CALLS=true`, `OUTBOUND_TRUNK_ID`, and restart the API. Before real use set `HEDONFIT_TEST_MODE=false`.
7. **Tests**: `.venv\Scripts\python -m unittest discover tests` (15 tests, no network needed).

Testing tips: `HEDONFIT_STORE=memory` keeps data inside one process, which is only useful when the API and worker are not both needed; they do not share memory. To test without disturbing a live worker, start a second worker with a different `AGENT_NAME` (set the same value for the API).

---

## 10. Status: what has and has not been verified

Verified:
- All 15 automated tests pass (booking rules, capacity, clock handling, reminders, confirmation retries, API endpoints, password, prompts load, tools build).
- A real browser test call: the dashboard page started a call, the agent joined LiveKit and spoke the Hindi greeting, captions appeared, hang-up worked (headless Chrome with a fake microphone, the built static site, local backend).
- A real typed conversation with the live Gemini model: the agent called get_today, check_slots, book_appointment and end_call, said the right lines, and the call was saved with a transcript and a 90-second audio recording (using in-memory storage).
- The Supabase tables exist and are readable.

Not yet verified:
- A long spoken conversation with a human voice, especially Gujarati and Hindi, number reading and pronunciation.
- Writing live-call bookings, calls and recordings into the real Supabase (reads work; writes were tested only in memory).
- Anything through Vobiz: incoming calls, outgoing calls, call transfer, automatic reminder and confirmation calls.
- Deployment: the static dashboard build (`frontend/out`) was served and used locally against a local backend, but nothing has been deployed (for example to Render) and no HTTPS setup has been tried.

Open items and known limits:
- **Studio hours are placeholders** until the real ones are saved in Studio Settings.
- The receptionist conversation after a transfer is not recorded (the call leaves LiveKit).
- Unanswered reminder calls are not retried; confirmation calls are retried once.
- Low-budget pending bookings get no automatic call by design.
- The reminder greeting reads the 24-hour time (for example 17:00); it should be spoken as words.
- The agent occasionally improvises a sentence when asking for a phone number.
- Logo: place the file at `frontend/public/logo.png` (the text "Hedonfit" shows until then).

Security notes:
- The dashboard has one shared password and no user accounts. Use a strong one and HTTPS when deployed.
- The older `server.py` dashboard has **no login**; do not expose it publicly.
- `password.txt` and `outbound_trun_username_pass.txt` in the project root hold credentials and are not in `.gitignore`. Do not commit them.
- Recordings and transcripts contain clients' voices and phone numbers. Tell callers they are recorded where the law requires it.
