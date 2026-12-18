#!/usr/bin/env bash
# P9 one-variable experiment: Ollama num_thread on 3 mid-size dev questions, same run window.
set -e
cd "$(dirname "$0")/../../.."
IDS=G5-R015,G5-D029,G5-R055
for nt in 0 6 10; do
  .venv/Scripts/python -u scripts/profile_p9.py --label "threads_${nt}" --ids $IDS $( [ "$nt" != 0 ] && echo --num-thread $nt ) | grep -E "^G5|p50_ms"
done
