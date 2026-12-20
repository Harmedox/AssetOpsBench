#!/bin/bash
# The key is fixed here, in tests/, which the agent cannot see. Missing output scores 0.
expected=3
actual=$(tr -d '[:space:]' < /app/output/count.txt 2>/dev/null || true)
if [ "$actual" = "$expected" ]; then
  echo 1 > /logs/verifier/reward.txt
else
  echo 0 > /logs/verifier/reward.txt
fi
