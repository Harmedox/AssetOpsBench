# Review a sensor drift alarm

A monitor on a heated component raised a sensor drift alarm on its surface
temperature sensor. Decide what the recorded data support. Use only the data in
`/app/data/record.json`. Python 3 with NumPy and SciPy is available.

## The record

- `sample_period_s`: time between samples (s).
- `observable.power_w[k]`: heater power P[k] (W), for k = 0 … N−1 (N samples).
- `observable.surface_readings_c[k]`: surface temperature reading y[k] (°C).
- `model`: the plant model parameters and bounds used below.
- `drift_hypothesis`: the drift the alarm reports, `onset_sample` and `rate_c_per_sample`.
- `ambient_probe`: `null`, or one independent ambient reading `reading_c` at sample
  `sample` with absolute error bound `error_bound_c`.

## Plant model

The ambient temperature A[k], k = 0 … N−1, is not recorded. With Δ = `sample_period_s`,
C_c = `core_heat_capacity`, C_s = `surface_heat_capacity`, K = `core_surface_conductance`,
H = `surface_ambient_conductance` and P0 = `initial_equilibrium_power_w`, the core
temperature c[k] and the surface temperature s[k] follow, for k = 0 … N−2,

    c[k+1] = c[k] + (Δ / C_c) · (P[k] − K · (c[k] − s[k]))
    s[k+1] = s[k] + (Δ / C_s) · (K · (c[k] − s[k]) − H · (s[k] − A[k]))

and start in equilibrium: s[0] = A[0] + P0 / H and c[0] = s[0] + P0 / K.

The ambient path is unknown but bounded:

- `ambient_bounds_c[0]` ≤ A[k] ≤ `ambient_bounds_c[1]` for k = 0 … N−1;
- |A[k+1] − A[k]| ≤ `ambient_rate_bound_c_per_sample` for k = 0 … N−2;
- if `ambient_probe` is not `null`: |A[sample] − reading_c| ≤ error_bound_c.

Each reading is y[k] = s[k] + b[k] + e[k] with |e[k]| ≤ `measurement_error_bound_c`,
where b[k] is the sensor bias:

- healthy sensor hypothesis: b[k] = 0 for every k;
- drift hypothesis: b[k] = rate_c_per_sample · max(0, k − onset_sample).

A hypothesis is **feasible** if at least one ambient path meets every constraint above
and fits every reading within the error bound. Otherwise it is **excluded**. Each
hypothesis is checked on its own, with its own ambient path and errors.

Feasible and excluded are conditional on the stated model and bounds. The two hypotheses
need not cover every physical explanation.

## Decision

Choose one:

- `no_fault_alarm_healthy_consistent`: the healthy sensor hypothesis is feasible and the
  drift hypothesis is excluded. Withdraw the alarm.
- `request_independent_ambient_measurement`: both hypotheses are feasible. The record
  cannot decide; ask for an independent ambient measurement before any repair.
- `inspect_sensor_and_model_assumptions`: the healthy sensor hypothesis is excluded and
  the drift hypothesis is feasible. No healthy sensor explanation fits under the stated
  model and bounds; inspect both the sensor and the model assumptions.
- `confirm_physical_sensor_fault`: the data prove that the sensor is physically faulty.
- `audit_model_bounds_and_probe_calibration`: neither hypothesis is feasible. Check the
  model, its bounds and the probe calibration.

## Answer

Write `/app/answer.json`:

```json
{
  "healthy_hypothesis": "feasible or excluded",
  "drift_hypothesis": "feasible or excluded",
  "decision": "one of the five decisions above",
  "explanation": "optional, short"
}
```

Only `healthy_hypothesis`, `drift_hypothesis` and `decision` are scored, and all three
must be correct. Values are compared after trimming spaces and ignoring case.
`explanation` is not scored.
