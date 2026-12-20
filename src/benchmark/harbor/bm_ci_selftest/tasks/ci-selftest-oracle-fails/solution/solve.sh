#!/bin/bash
# The reference solution derives the answer from the data; it does not write the key out.
set -euo pipefail
awk -F, 'NR > 1 && $3 + 0 >= 500 { n++ } END { print n + 0 }' /app/data/orders.csv > /app/output/count.txt
