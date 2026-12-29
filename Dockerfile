# Aria herself, for LiveKit's servers. The web page is separate and runs on Vercel.
FROM python:3.12-slim

# AGENT_NAME keeps the online Aria apart from a copy running on a laptop.
ENV PYTHONUNBUFFERED=1 AGENT_NAME=aria-online

# LiveKit loads its own model for noticing the end of a sentence, which takes 450 MB. Deepgram
# does that job here, so the model would only fill the memory.
ENV LIVEKIT_AGENTS_PRELOAD_LOCAL_INFERENCE=0

WORKDIR /app
COPY requirements.txt .
COPY backend/requirements.txt backend/
RUN pip install --no-cache-dir -r requirements.txt

WORKDIR /app/backend
COPY backend/aria aria
# Saves this work each time Aria wakes up.
RUN python -m compileall -q aria

RUN useradd --create-home aria
USER aria
CMD ["python", "-m", "aria.agent", "start"]
