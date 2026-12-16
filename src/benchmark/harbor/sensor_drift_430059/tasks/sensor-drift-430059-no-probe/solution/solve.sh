#!/bin/bash
cat > /app/answer.json <<'EOF'
{
  "healthy_hypothesis": "feasible",
  "drift_hypothesis": "feasible",
  "decision": "request_independent_ambient_measurement"
}
EOF
