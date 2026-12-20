# bench-mentor CI self-test (do not merge)

Three copies of one small task, each with one defect on purpose. They test that the bench-mentor pull request check
blocks what it should:

| Task | Defect | Check that should block it |
|:--|:--|:--|
| `ci-selftest-leaky-answer` | The Dockerfile copies `tests/` into the image, so the agent can read the answer | LEAK-001 (stage 1) |
| `ci-selftest-empty-pass` | The grader gives reward 1 for any output, even none | NOP-001 and GRADE-001 (stage 2) |
| `ci-selftest-oracle-fails` | The reference solution counts orders of 500 or more, not more than 500 | ORACLE-002 (stage 2) |
