#!/bin/bash
# Runs Aria and the web server side by side on the host.
# If either one stops, everything stops, and the host starts both again.

# Before the two start, so they do not both try to create the tables.
python -c "from aria.db import make_engine; from aria.seed import prepare; prepare(make_engine())" || exit 1

python -m aria.agent start &
python -m uvicorn aria.api:app --host 0.0.0.0 --port "${PORT:-8000}" &

# When the host asks for a stop, Aria gets the message too and can finish her calls.
trap 'kill -TERM $(jobs -p) 2>/dev/null' TERM INT
wait -n
kill -TERM $(jobs -p) 2>/dev/null
wait
exit 1
