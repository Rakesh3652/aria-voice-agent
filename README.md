# Aria: AI voice support agent

Aria answers customer calls for a mock skincare brand, Aura Skincare. She finds
orders, cancels them when the policy allows it, and passes the call to a person
when it does not.

**Status:** in progress. Voice calls and the control panel work on a laptop, in
English, Hindi and Hinglish. The call records, call history, quality score and online version
are not built yet.

## How it works

```mermaid
flowchart LR
  B[Browser: microphone and speaker] <-->|live audio| L[LiveKit]
  L <--> A[Aria: agent.py]
  A -->|speech to text| S1[Sarvam saaras v4]
  A -->|what to say or do| S2[Sarvam 105b]
  A -->|text to speech| S3[Sarvam bulbul v4]
  A --> T[Three tools: tools.py]
  T --> D[(Orders, transcript, handoffs)]
  B -->|start a call, sample orders| W[Web server: api.py]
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
| `backend/aria/speech.py` | Reads codes like ORD-104 aloud one digit at a time |
| `backend/aria/notes.py` | Leaves out manager notes that try to change store policy |
| `backend/aria/language.py` | Decides if Aria answers in English, Hindi or Hinglish |
| `backend/aria/spoken.py` | Turns "ek sau teen" or "one oh three" into `ORD-103` |
| `backend/aria/seed.py` | The six sample orders |
| `backend/aria/models.py` | Database tables |
| `backend/tests/` | One test for each rule |

## Set up (Windows, Python 3.12)

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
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
