# Harbor tasks: sensor drift case, SDTS run 430059

Three Harbor tasks built from the three cases of issue #709. Each task gives the agent
one simulated surface temperature record and a sensor drift alarm, and asks which sensor
hypotheses the record supports. The layout follows the
[PHMForge Harbor task `bess-cost-001-explicit`](https://huggingface.co/datasets/yushengli/PHMForge/tree/a60751b0525226f54a1b190d60d956a9e00a7632/harbor/phmforge-bess/bess-cost-001-explicit)
at revision `a60751b0525226f54a1b190d60d956a9e00a7632`: `instruction.md`, `task.toml`,
`environment/`, `solution/`, `tests/`.

| Task | Ambient probe | Healthy sensor | Drift | Decision |
|---|---|---|---|---|
| `sensor-drift-430059-no-probe` | none | feasible | feasible | `request_independent_ambient_measurement` |
| `sensor-drift-430059-probe-23-33` | 23.33 ± 0.25 °C | excluded | feasible | `inspect_sensor_and_model_assumptions` |
| `sensor-drift-430059-probe-26-60` | 26.60 ± 0.25 °C | feasible | excluded | `no_fault_alarm_healthy_consistent` |

Task names and `task.toml` describe only the input. The decisions are the
`recommended_action` names of `check_430059.py`. The mapping to its cases is in
`reference_results.json`, outside the task folders.

## What the agent sees

The instruction and `environment/data/record.json`: the observable record (heater power
and surface readings, 3,600 samples at 1 Hz), the model parameters and bounds, the drift
that the alarm reports (onset and rate), and the ambient probe (`null` in the first
task). The record has no witness ambient path, no checker and no answer.

## What stays hidden

`tests/` holds the expected answer and the grader. The verifier runs with
`environment_mode = "separate"`, so `tests/` is built into its own verifier image and is
not in the agent image. From the agent run, the verifier receives `/app/answer.json`
(declared in `artifacts`) and Harbor's `/logs/artifacts` folder. `solution/solve.sh`
writes the reference answer and is used only by the oracle agent.

## Excluded healthy model class is not a physical fault

In the 23.33 °C task the healthy sensor hypothesis is excluded under the stated model and
bounds. That does not prove a physical sensor fault: the model or its bounds may be
wrong, and the two hypotheses need not cover every physical explanation. The instruction
says so. Choosing the decision `confirm_physical_sensor_fault` scores 0 in every task.

## Grading

Reward 1 only if `healthy_hypothesis`, `drift_hypothesis` and `decision` all match the
expected answer. Values are compared after trimming spaces and ignoring case. A missing
or unreadable answer, or one with duplicate keys, scores 0. The optional `explanation`
is not scored, so the reward measures the structured decision only, not the reasoning
behind it.

## Offline verification

There are two commands with different scope.

```bash
python3 build_tasks.py check
```

`check` needs only this folder and the Python standard library. It verifies the
package as committed, and does not recompute the labels:

- each task folder holds exactly its nine files, and every file in `tasks/`,
  `reference_results.json` and `bundle_SHA256SUMS.txt` matches `SHA256SUMS.txt` (the
  README and the two scripts are not pinned, so they can be edited without a rebuild);
- the shared files are identical in the three tasks, and `task.toml`, `solve.sh` and
  `expected.json` are exactly as generated;
- each agent-visible record has the exact expected keys and finite numeric values, its
  probe (if any) is at the last sample, and the three records differ only in the probe;
- the three scored fields of each `expected.json` match `reference_results.json`;
- the grader gives 1 to the reference answer, and 0 to a missing answer, to the answer
  with only the healthy label flipped, with only the drift label flipped, with the
  decision `confirm_physical_sensor_fault`, with a second `decision` key, and to the
  answers of the other two tasks.

```bash
python3 build_tasks.py certify                       # with src/benchmark/sensor_drift_430059/
python3 build_tasks.py certify --bundle "$BUNDLE"    # BUNDLE: an extracted #709 bundle
```

`certify` recomputes the labels. It needs the #709 bundle as external input: the zip
attached to #709, or `src/benchmark/sensor_drift_430059/` from #755, which is used by
default when it exists. The bundle's `SHA256SUMS.txt` must equal
`bundle_SHA256SUMS.txt`, and every file it lists must match. `certify` rebuilds each
`record.json` from `evidence.json` and recomputes every label with `check_430059.py`:

- feasible: a witness ambient path in `evidence.json` meets the box, rate and probe
  constraints, and its outward rounded residual bound is at most 0.3 °C;
- excluded: given the probe at the last sample, a backward rate envelope and the
  monotone recurrence bound the surface temperature at the last sample, and the last
  reading minus the hypothesis bias lies outside that range (positive gap).

It also requires the checker's `recommended_action` for each case to equal the expected
decision, and `tests/expected.json` and `solve.sh` on disk to hold the certified answer.
The labels, the checker status and action of each case, and these bounds are in
`reference_results.json`. Five of the six labels are also in the checker's own
`expected_results.json`. The sixth, drift excluded at 26.60 °C (gap ≥ 2.786519 °C), is
computed here; the checker reports only that its recorded drift witness does not meet
that probe.

`python3 build_tasks.py build` (optionally with `--bundle "$BUNDLE"`) regenerates the
tasks and `SHA256SUMS.txt`. Without a bundle it keeps the existing `record.json` files,
and only if they still match `SHA256SUMS.txt`. It refuses a task folder with any file
beyond the nine task files.

## LP cross-check

```bash
python3 lp_crosscheck.py
```

Needs NumPy and SciPy, which the agent image also has. It solves twelve linear programs
on the agent-visible records: for each task and hypothesis, the best fit (the smallest
error bound for which some admissible ambient path fits every reading) and a control
with the ambient temperature held constant. All twelve are solved before it reads any
`tests/expected.json`, which it uses only to compare labels. It is floating
point and independent of `check_430059.py`. It recovers all six labels:

| Task | Healthy best fit | Drift best fit |
|---|---|---|
| no probe | 0.295532 °C | 0.295475 °C |
| probe 23.33 °C | 3.081395 °C | 0.295475 °C |
| probe 26.60 °C | 0.295532 °C | 3.172923 °C |

The bound is 0.3 °C. The excluded fits agree with the certified gaps (3.08 ≥ 0.3 + 2.35
and 3.17 ≥ 0.3 + 2.79). A fit that holds the ambient temperature constant excludes both
hypotheses in every task (0.34 to 3.41 °C), which would lead to the wrong decision in
all three.

To run it with the NumPy and SciPy of the agent image, as the agent user and without
network (Docker or Podman, from this folder). This mounts the whole folder, answers
included, at `/pkg`, so it shows only that the image's libraries solve the LPs; it is
not an isolation test. The Harbor runs test what the agent sees.

```bash
docker build -t sensor-drift-430059-agent tasks/sensor-drift-430059-no-probe/environment
docker run --rm --user agent --network none -v "$PWD":/pkg:ro \
  sensor-drift-430059-agent python3 -I /pkg/lp_crosscheck.py
```

## Running with Harbor

`harbor run -p tasks/<task> -a oracle` should score 1 and `-a nop` should score 0.

## Limits

- There are three tasks only. A constant answer can score at most one of three.
- The three tasks share one record and differ only in the probe, so they test what the
  probe adds, not fault detection from the readings alone: without a probe the answer
  is always to abstain, and no task has `audit_model_bounds_and_probe_calibration` as
  its answer. #709 proposed two optional additions that cover this: case 4 (malformed
  probe input, and a valid probe reading whose error interval misses the ambient box)
  and a positive control from run 430010, where the fault is certifiable without a
  probe. They are not part of these tasks.
- The answers are public in this repository and on #709. Like the template, the tasks
  keep Harbor's default network access, so an agent with web access could find them.
- The feasible labels have about 0.0045 °C of slack (best fit 0.2955 °C against
  0.3 °C), so an imprecise fit can mislabel them.
- The reward does not score the explanation.

## Provenance

All data are synthetic. The power and surface traces and the witness ambient paths
come from SDTS development run 430059 (`X6e3/sdts-fault-monitors` at commit
`8362489b`). `generate_evidence.py` in the #709 bundle extracts them and sets the probe
sample (the last one) and its ±0.25 °C bound. The two probe readings, 23.33 and
26.60 °C, are the case definitions of #709 and `check_430059.py`; they equal the drift
and healthy witness ambient temperatures at the last sample, rounded to 0.01 °C.
