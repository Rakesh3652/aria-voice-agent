# Aria: AI voice support agent

Aria answers customer calls for a mock skincare brand, Aura Skincare. She finds
orders, cancels them when the policy allows it, and passes the call to a person
when it does not.

**Try it:** https://aria-voice-agent-lac.vercel.app (use Chrome and allow the microphone). The page
lists six sample orders to ask about.

**Status:** everything in the brief is built and works online, in English, Hindi and Hinglish.

## How it works

```mermaid
flowchart LR
  B[Browser: microphone and speaker] <-->|live audio| L[LiveKit]
  L <--> A[Aria: agent.py]
  A -->|speech to text| S1[Deepgram Nova-3]
  A -->|what to say or do| S2[Gemma 4 31B]
  A -->|text to speech| S3[Cartesia Sonic 3.6]
  A --> T[Three tools: tools.py]
  T --> D[(Orders, transcript, call records)]
  B -->|start a call, settings, history| W[Web server: api.py]
  W --> D
```

All three services run through LiveKit, so one account and one set of keys is enough.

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
| `backend/aria/quality.py` | Scores the call when it ends |
| `backend/aria/pace.py` | Speaks at exactly the speed on the slider |
| `backend/aria/speech.py` | Reads codes like ORD-104 aloud one digit at a time |
| `backend/aria/notes.py` | Leaves out manager notes that try to change store policy |
| `backend/aria/language.py` | Decides if Aria answers in English, Hindi or Hinglish |
| `backend/aria/spoken.py` | Turns "ek sau teen" or "one oh three" into `ORD-103` |
| `backend/aria/seed.py` | The six sample orders |
| `backend/aria/models.py` | Database tables |
| `backend/tests/` | One test for each rule |
| `backend/evals/` | Measures how often the quality score is right |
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
- The model can misjudge a call, for example by marking an unanswered question as resolved.
- Anyone who can open the page can read every call and change the settings. A real shop would
  need a manager sign-in.
- Five calls can run at once, and each ends after 10 minutes, so a public link cannot run up a
  large bill.

## Make it your own: call quality score (option C)

It helps the support manager, who cannot listen to every call. Each call gets a score out of 100 for
accuracy and for policy, with Aria's exact words for every mark lost, so a bad answer takes seconds to
find. I chose it because a voice agent can sound confident and still be wrong, and a shop needs to know.

How it works, in `quality.py`:

1. The language model gets the transcript, the facts of the orders that were checked, and the policies.
   For each of Aria's lines it writes what she said, what is true, and which rule she broke, if any.
2. The code adds lines that tell an order's status before the caller was checked, because the model
   often missed those.
3. A second look at only these lines decides if marks are lost. It also sees the manager's notes, which may
   add an offer but never change a policy.
4. The code copies the quote from the transcript and takes off fixed marks, from 25 to 50. The model
   writes neither, so it cannot invent a quote.
5. Code alone finds leaked names, leaked or invented tracking IDs, and offers to cancel that nobody asked for.

A call is "Not scored" if the customer said nothing or the check failed. That never shows as full marks.

**How often is it right?** `python -m evals.quality` tries it on 88 made-up calls. With the model
used now, in one run, 41 of 42 good calls kept full marks, and 45 of 46 bad calls lost marks on exactly the bad line.
The rules were improved using these same calls, so expect a little less on real ones. What it misses most
is a wrong number of days, such as "tomorrow" instead of "in 2 days". So full marks mean "no mistake found",
not "no mistake", and the page says so.

## When something breaks

The customer always gets a message on the page, and the call ends instead of hanging. If Aria still has a
voice, she also says sorry. Each case below was tested by breaking that part on purpose.

| What breaks | What the customer sees |
|---|---|
| Speech to text, the AI model or the voice | Which one is not working, and to try again in a few minutes |
| A service that goes silent without an error | The same message, once Aria has kept them waiting for 10 seconds in total |
| The order database | That orders cannot be looked up |
| The call service (LiveKit), or the internet | That it cannot be reached. In a call: "Reconnecting", then the end after 15 seconds |
| Aria herself crashes | "The call stopped unexpectedly", after about 25 seconds, when LiveKit notices |
| The microphone | If it is blocked, missing or used by another app |

The call record is then `UNRESOLVED` and starts with the reason. If the database is down there is no record.

## What is missing

- The handoff is simulated: no real person joins the call.
- There is no sign-in, so anyone with the link can read calls and change settings.
- Calls come from the web page. A real phone number is not connected.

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

Put your LiveKit keys in `.env`. Then run each command in its own window,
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

- LiveKit's free plan includes $2.50 a month for the speech, AI and voice services. By their list prices that
  is roughly 35 to 40 calls of three minutes. When it is used up, calls fail with a clear message until the next
  month, and nothing is charged.

Aria first used Sarvam, which is made for Indian languages, but its free credit is given only once and testing
used it up. The services now were chosen by testing: Deepgram's Hindi mode wrote down 13 of 13 test lines
correctly in English, Hindi and Hinglish, while its "multi" mode failed on short answers like "haan ji".

Render's free plan was too small: a tenth of a processor, while one call needs several times that.

1. Put the keys from `.env.example` in a file named `.env.online`, with the PostgreSQL address and
   `AGENT_NAME=aria-online`. Git ignores this file.
2. Create the tables and sample orders once: set `DATABASE_URL` and run `python -m aria.seed`.
3. Aria: run `lk agent create` in this folder. It builds the `Dockerfile`.
4. The page: import this repository in Vercel, choose `backend` as the root folder, and add the keys.

To run the tests on PostgreSQL, set `TEST_DATABASE_URL` to an empty database.
