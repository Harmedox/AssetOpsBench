#!/bin/bash
cat > /app/answer.json <<'EOF'
{
  "healthy_hypothesis": "excluded",
  "drift_hypothesis": "feasible",
  "decision": "inspect_sensor_and_model_assumptions"
}
EOF
