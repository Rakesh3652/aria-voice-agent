# Aria: AI voice support agent

Aria answers customer calls for a mock skincare brand, Aura Skincare. She finds
orders, cancels them when the policy allows it, and passes the call to a person
when it does not.

**Try it:** https://aria-voice-agent-lac.vercel.app (use Chrome and allow the microphone). The page
lists six sample orders to ask about.

**Status:** in progress. Voice calls, the control panel, call records and call history work online,
in English, Hindi and Hinglish. The quality score, and a clear message when a voice or AI service is
down, are not built yet.

## How it works

```mermaid
flowchart LR
  B[Browser: microphone and speaker] <-->|live audio| L[LiveKit]
  L <--> A[Aria: agent.py]
  A -->|speech to text| S1[Sarvam saaras v4]
  A -->|what to say or do| S2[Sarvam 105b]
  A -->|text to speech| S3[Sarvam bulbul v4]
  A --> T[Three tools: tools.py]
  T --> D[(Orders, transcript, call records)]
  B -->|start a call, settings, history| W[Web server: api.py]
  W --> D
```

The language model chooses which tool to call. The Python code decides if it is
allowed, so a clever caller cannot talk Aria into breaking a rule.

| Tool | Rule enforced in code |
|---|---|
| `get_order_details` | Order ID and last 4 phone digits must match. Stops after 3 wrong tries |
| `cancel_order` | Caller verified, order still in Processing, and a yes given after Aria asked |
| `transfer_to_human` | Always works, and saves the customer, order, reason and summary |

| File | What is in it |
|---|---|
| `backend/aria/tools.py` | The three tools |
| `backend/aria/agent.py` | The live call: listening, speaking, silence, transcript |
| `backend/aria/prompt.py` | Aria's instructions and the store policies |
| `backend/aria/settings.py`, `style.py` | The control panel settings, and how they change her words |
| `backend/aria/api.py`, `web/` | The web server and the page |
| `backend/aria/record.py` | Writes the call record when a call ends |
| `backend/aria/speech.py` | Reads codes like ORD-104 aloud one digit at a time |
| `backend/aria/notes.py` | Leaves out manager notes that try to change store policy |
| `backend/aria/language.py` | Decides if Aria answers in English, Hindi or Hinglish |
| `backend/aria/spoken.py` | Turns "ek sau teen" or "one oh three" into `ORD-103` |
| `backend/aria/seed.py` | The six sample orders |
| `backend/aria/models.py` | Database tables |
| `backend/tests/` | One test for each rule |
| `Dockerfile`, `requirements.txt` | Runs Aria on LiveKit's servers |
| `backend/index.py`, `backend/vercel.json` | Start the page on Vercel |

## The call record

When a call ends, Aria saves the record and shows it with the timed transcript.

- **From the code:** order, verified or not, tools used, handoff, language and voice settings.
  A handoff is always `ESCALATED`, and a caller who was never verified is never `RESOLVED`.
- **From the language model:** the reason for the call, the customer's mood, the summary, and
  whether anything was left unanswered. Its answer must use the allowed values. If the model is
  down, the record is still saved with `UNKNOWN` in those fields.

Good to know:

- The response time runs from the customer's last word, including the 0.4 seconds of quiet Aria
  waits for, to her first sound. It is measured on her side. In our test calls the customer heard
  her about 0.4 seconds later than shown.
- The fixed sentence before a handoff shows no response time.
- The model can misjudge a call. In 42 test descriptions it marked one unanswered question as resolved.
- Anyone who can open the page can read every call and change the settings. A real shop would
  need a manager sign-in.
- Five calls can run at once, and each ends after 10 minutes, so a public link cannot run up a
  large bill.

## Set up (Windows, Python 3.12)

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
copy ..\.env.example ..\.env
.venv\Scripts\python -m aria.seed
.venv\Scripts\python -m pytest
```

Without a `DATABASE_URL`, orders are saved in a local SQLite file.

## Make a call

Put your LiveKit and Sarvam keys in `.env`. Then run each command in its own window,
from the `backend` folder, and open http://localhost:8000 in Chrome.

```powershell
.venv\Scripts\python -m aria.agent dev
```

```powershell
.venv\Scripts\python -m uvicorn aria.api:app
```

## Put it online

| Part | Where | Why there |
|---|---|---|
| The page and its API | Vercel, Mumbai | It only runs when someone opens or uses the page |
| Aria | LiveKit Cloud, Mumbai | She must hold a live call for minutes, which Vercel is not made for |
| Orders, settings and calls | Supabase PostgreSQL, Mumbai | Aria reads the settings before each reply, so a faraway database would slow her down |

All three have a free plan. What that costs in return:

- When nobody is calling, LiveKit may put Aria to sleep. The next caller then waits about 10 to 20
  seconds, and the page says so.
- LiveKit gives 1,000 call minutes a month. Supabase pauses a database after a week without use.

Render's free plan was too small: a tenth of a processor, while one call needs several times that.

1. Put the keys from `.env.example` in a file named `.env.online`, with the PostgreSQL address and
   `AGENT_NAME=aria-online`. Git ignores this file.
2. Create the tables and sample orders once: set `DATABASE_URL` and run `python -m aria.seed`.
3. Aria: run `lk agent create` in this folder. It builds the `Dockerfile`.
4. The page: import this repository in Vercel, choose `backend` as the root folder, and add the keys.

To run the tests on PostgreSQL, set `TEST_DATABASE_URL` to an empty database.
