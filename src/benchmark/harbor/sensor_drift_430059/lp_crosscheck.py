"""Recover the task labels with a linear program on the agent-visible data.

Needs NumPy and SciPy, which the agent image also has.

    python3 lp_crosscheck.py

For each task and hypothesis, the LP finds the smallest t such that one ambient path
meets the box, rate and probe constraints and fits every reading within t. The
hypothesis is feasible if t <= measurement_error_bound_c. All LPs are solved from
environment/data/record.json first; tests/expected.json is read only afterwards, to
compare the labels. This is floating point and independent of check_430059.py. It also
checks that a fit with the ambient temperature held constant excludes both hypotheses
in every task.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix

HERE = Path(__file__).resolve().parent
INFEASIBLE = 2  # scipy.optimize.linprog status


def entries(rows, cols, value: float) -> tuple:
    cols = np.atleast_1d(cols)
    rows = np.broadcast_to(rows, cols.shape)
    return rows, cols, np.full(cols.shape, value)


def matrix(blocks: list, shape: tuple) -> coo_matrix:
    rows, cols, values = (np.concatenate(part) for part in zip(*blocks, strict=True))
    return coo_matrix((values, (rows, cols)), shape=shape).tocsr()


def min_max_residual(record: dict, bias: np.ndarray) -> float:
    model = record["model"]
    power = np.asarray(record["observable"]["power_w"], dtype=float)
    readings = np.asarray(record["observable"]["surface_readings_c"], dtype=float)
    target = readings - bias
    n = len(power)
    dt = record["sample_period_s"]
    a = dt * model["core_surface_conductance"] / model["core_heat_capacity"]
    b1 = dt * model["core_surface_conductance"] / model["surface_heat_capacity"]
    b2 = dt * model["surface_ambient_conductance"] / model["surface_heat_capacity"]
    p0 = model["initial_equilibrium_power_w"]
    amb, srf, core, t = 0, n, 2 * n, 3 * n  # columns: A[k], s[k], c[k], then t
    i = np.arange(n - 1)
    k = np.arange(n)

    rc, rs = 2 + i, n + 1 + i  # core and surface recurrence rows
    a_eq = matrix(
        [
            entries(0, srf, 1.0),
            entries(0, amb, -1.0),
            entries(1, core, 1.0),
            entries(1, srf, -1.0),
            entries(rc, core + i + 1, 1.0),
            entries(rc, core + i, -(1 - a)),
            entries(rc, srf + i, -a),
            entries(rs, srf + i + 1, 1.0),
            entries(rs, core + i, -b1),
            entries(rs, srf + i, -(1 - b1 - b2)),
            entries(rs, amb + i, -b2),
        ],
        (2 * n, 3 * n + 1),
    )
    b_eq = np.concatenate(
        [
            [p0 / model["surface_ambient_conductance"]],
            [p0 / model["core_surface_conductance"]],
            dt * power[:-1] / model["core_heat_capacity"],
            np.zeros(n - 1),
        ]
    )

    up, down = 2 * n + i, 3 * n - 1 + i  # ambient rate rows
    a_ub = matrix(
        [
            entries(k, srf + k, -1.0),
            entries(k, np.full(n, t), -1.0),
            entries(n + k, srf + k, 1.0),
            entries(n + k, np.full(n, t), -1.0),
            entries(up, amb + i + 1, 1.0),
            entries(up, amb + i, -1.0),
            entries(down, amb + i, 1.0),
            entries(down, amb + i + 1, -1.0),
        ],
        (4 * n - 2, 3 * n + 1),
    )
    rate = model["ambient_rate_bound_c_per_sample"]
    b_ub = np.concatenate([-target, target, np.full(2 * (n - 1), rate)])

    lo, hi = model["ambient_bounds_c"]
    bounds = [(lo, hi)] * n + [(None, None)] * (2 * n) + [(0, None)]
    probe = record["ambient_probe"]
    if probe is not None:
        reading, error = probe["reading_c"], probe["error_bound_c"]
        p_lo, p_hi = max(lo, reading - error), min(hi, reading + error)
        if p_lo > p_hi:
            return float("inf")
        bounds[probe["sample"]] = (p_lo, p_hi)

    cost = np.zeros(3 * n + 1)
    cost[t] = 1.0
    result = linprog(cost, a_ub, b_ub, a_eq, b_eq, bounds=bounds, method="highs")
    if result.status == INFEASIBLE:
        return float("inf")
    if not result.success:
        raise RuntimeError(result.message)
    return float(result.fun)


def solve_task(task: Path) -> dict:
    """Best fits per hypothesis, from the agent-visible record only."""
    data = task / "environment" / "data" / "record.json"
    record = json.loads(data.read_text(encoding="utf-8"))
    constant = copy.deepcopy(record)
    constant["model"]["ambient_rate_bound_c_per_sample"] = 0.0
    delta = record["model"]["measurement_error_bound_c"]
    drift = record["drift_hypothesis"]
    k = np.arange(len(record["observable"]["power_w"]))
    biases = {
        "healthy": np.zeros(len(k)),
        "drift": drift["rate_c_per_sample"] * np.maximum(0, k - drift["onset_sample"]),
    }
    fits = {}
    for name, bias in biases.items():
        best = min_max_residual(record, bias)
        fits[name] = {
            "best": best,
            "label": "feasible" if best <= delta else "excluded",
            "constant": min_max_residual(constant, bias),
            "delta": delta,
        }
    return fits


def main() -> int:
    tasks = sorted((HERE / "tasks").iterdir())
    results = {task: solve_task(task) for task in tasks}
    # Every LP is solved above; the expected answers are read only from here on.
    mismatches = 0
    for task, fits in results.items():
        expected = json.loads((task / "tests" / "expected.json").read_text("utf-8"))
        for name, fit in fits.items():
            ok = fit["label"] == expected[f"{name}_hypothesis"]
            ok = ok and fit["constant"] > fit["delta"]
            mismatches += not ok
            print(
                f"{task.name}: {name} best fit {fit['best']:.6f} °C -> "
                f"{fit['label']}; constant ambient {fit['constant']:.6f} °C "
                f"({'OK' if ok else 'MISMATCH'})"
            )
    print("LP CROSS-CHECK " + ("FAIL" if mismatches else "PASS"))
    return 1 if mismatches else 0


if __name__ == "__main__":
    sys.exit(main())
