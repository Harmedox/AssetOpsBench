#!/bin/bash
cat > /app/answer.json <<'EOF'
{
  "healthy_hypothesis": "feasible",
  "drift_hypothesis": "excluded",
  "decision": "no_fault_alarm_healthy_consistent"
}
EOF
