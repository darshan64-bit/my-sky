#!/bin/bash
# Starts both programs of My Sky. When one of them ends, the container ends, and Docker starts it again.
cd /usr/share/my-sky || exit 1
python3 prepare.py || { sleep 20; exit 1; }
python3 collector.py & collector=$!
python3 app.py & website=$!
trap 'kill $collector $website 2>/dev/null' TERM INT
wait -n; code=$?
kill $collector $website 2>/dev/null
wait
exit $code
