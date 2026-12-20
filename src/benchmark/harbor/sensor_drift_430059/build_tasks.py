"""Build, check and certify the Harbor tasks of the run 430059 sensor drift case (#709).

Python 3 standard library only.

    python3 build_tasks.py check                  # offline verification
    python3 build_tasks.py build [--bundle DIR]   # regenerate the tasks
    python3 build_tasks.py certify [--bundle DIR] # recompute every label

DIR is the #709 bundle: the zip attached to #709, or src/benchmark/sensor_drift_430059/
from #755, which is the default when it exists. Its SHA256SUMS.txt must equal
bundle_SHA256SUMS.txt. build without a bundle keeps the existing record.json files.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
TASKS = HERE / "tasks"
MANIFEST = HERE / "SHA256SUMS.txt"
REFERENCE = HERE / "reference_results.json"
BUNDLE_SUMS = HERE / "bundle_SHA256SUMS.txt"
DEFAULT_BUNDLE = HERE.parents[1] / "sensor_drift_430059"
RECORD = "environment/data/record.json"
SHARED = (
    "instruction.md",
    "environment/Dockerfile",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/grade.py",
)
TASK_FILES = {
    "instruction.md",
    "task.toml",
    "environment/Dockerfile",
    RECORD,
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/expected.json",
    "tests/grade.py",
    "tests/test.sh",
}
AGENT_KEYS = {
    "sample_period_s",
    "observable",
    "model",
    "drift_hypothesis",
    "ambient_probe",
}
SCHEMA = {
    "observable": {"power_w", "surface_readings_c"},
    "model": {
        "core_heat_capacity",
        "surface_heat_capacity",
        "core_surface_conductance",
        "surface_ambient_conductance",
        "initial_equilibrium_power_w",
        "measurement_error_bound_c",
        "ambient_rate_bound_c_per_sample",
        "ambient_bounds_c",
    },
    "drift_hypothesis": {"onset_sample", "rate_c_per_sample"},
}
PROBE_KEYS = {"sample", "reading_c", "error_bound_c"}
FIELDS = ("healthy_hypothesis", "drift_hypothesis", "decision")
FLIP = {"feasible": "excluded", "excluded": "feasible"}

CASES = [
    {
        "slug": "no-probe",
        "checker_case": "case_1_no_probe",
        "probe": None,
        "answer": ("feasible", "feasible", "request_independent_ambient_measurement"),
    },
    {
        "slug": "probe-23-33",
        "checker_case": "case_2_drift_probe_23_33",
        "probe": (23.33, 0.25),
        "answer": ("excluded", "feasible", "inspect_sensor_and_model_assumptions"),
    },
    {
        "slug": "probe-26-60",
        "checker_case": "case_3_healthy_probe_26_60",
        "probe": (26.60, 0.25),
        "answer": ("feasible", "excluded", "no_fault_alarm_healthy_consistent"),
    },
]

TASK_TOML = """schema_version = "1.4"
source = "AssetOpsBench #709: synthetic record of SDTS development run 430059"
artifacts = ["/app/answer.json"]

[task]
name = "assetopsbench/sensor-drift-430059-{slug}"
description = "Review a sensor drift alarm on a temperature record ({probe_text})."
keywords = ["sensor drift", "identifiability", "thermal model", "maintenance decision"]

[metadata]
issue = 709

[verifier]
timeout_sec = 120
environment_mode = "separate"

[verifier.environment]
cpus = 1
memory_mb = 1024

[agent]
timeout_sec = 1800
user = "agent"

[environment]
build_timeout_sec = 900
cpus = 2
memory_mb = 4096
"""

SOLVE_SH = """#!/bin/bash
cat > /app/answer.json <<'EOF'
{answer}
EOF
"""


def fail(message: str) -> None:
    raise SystemExit(f"FAIL: {message}")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def task_dir(case: dict) -> Path:
    return TASKS / f"sensor-drift-430059-{case['slug']}"


def answer_of(case: dict) -> dict:
    return dict(zip(FIELDS, case["answer"], strict=True))


def generated_text(case: dict) -> dict[str, str]:
    if case["probe"] is None:
        probe_text = "no ambient probe"
    else:
        probe_text = "ambient probe {:.2f} ± {:.2f} °C".format(*case["probe"])
    toml = TASK_TOML.format(slug=case["slug"], probe_text=probe_text)
    answer = json.dumps(answer_of(case), indent=2)
    return {
        "task.toml": toml,
        "solution/solve.sh": SOLVE_SH.format(answer=answer),
        "tests/expected.json": answer + "\n",
    }


def record_text(evidence: dict, case: dict) -> str:
    probe = None
    if case["probe"] is not None:
        reading, bound = case["probe"]
        simulated = evidence["simulated_probe"]
        if bound != simulated["absolute_error_bound_c"]:
            fail("probe error bound differs from evidence.json")
        probe = {
            "sample": simulated["sample"],
            "reading_c": reading,
            "error_bound_c": bound,
        }
    witnesses = evidence["witnesses"]
    record = {
        "sample_period_s": evidence["sample_period_s"],
        "observable": evidence["observable"],
        "model": evidence["model"],
        "drift_hypothesis": {
            "onset_sample": witnesses["drift_onset_sample"],
            "rate_c_per_sample": witnesses["drift_per_sample_c"],
        },
        "ambient_probe": probe,
    }
    return json.dumps(record, allow_nan=False, separators=(",", ":")) + "\n"


def pinned_files() -> list[Path]:
    """Files listed in SHA256SUMS.txt: the task folders and the pinned results."""
    files = [p for p in TASKS.rglob("*") if p.is_file()]
    return sorted([*files, REFERENCE, BUNDLE_SUMS])


def write_manifest() -> None:
    lines = [f"{sha256(p)}  {p.relative_to(HERE).as_posix()}\n" for p in pinned_files()]
    MANIFEST.write_text("".join(lines), encoding="utf-8")


def read_sums(path: Path) -> dict[str, str]:
    sums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, rel = line.split("  ", 1)
        sums[rel] = digest
    return sums


def bundle_dir(value: str | None, *, required: bool) -> Path | None:
    if value is not None:
        return Path(value).resolve()
    if DEFAULT_BUNDLE.is_dir():
        return DEFAULT_BUNDLE
    if required:
        fail("no #709 bundle found: pass --bundle DIR")
    return None


def load_evidence(bundle: Path) -> dict:
    if (bundle / "SHA256SUMS.txt").read_bytes() != BUNDLE_SUMS.read_bytes():
        fail(f"{bundle}/SHA256SUMS.txt differs from bundle_SHA256SUMS.txt")
    for rel, digest in read_sums(BUNDLE_SUMS).items():
        if sha256(bundle / rel) != digest:
            fail(f"{bundle / rel} does not match bundle_SHA256SUMS.txt")
    return json.loads((bundle / "evidence.json").read_text(encoding="utf-8"))


def check_layout() -> None:
    """tasks/ holds exactly the three tasks, and each task exactly TASK_FILES."""
    names = {p.name for p in TASKS.iterdir()}
    if names != {task_dir(case).name for case in CASES}:
        fail(f"unexpected entries in tasks/: {sorted(names)}")
    for case in CASES:
        task = task_dir(case)
        files = {p.relative_to(task).as_posix() for p in task.rglob("*") if p.is_file()}
        if files != TASK_FILES:
            fail(
                f"{task.name}: unexpected or missing files {sorted(files ^ TASK_FILES)}"
            )


def check_kept_records() -> None:
    """Without a bundle, every record.json must still match SHA256SUMS.txt."""
    pinned = read_sums(MANIFEST)
    for case in CASES:
        path = task_dir(case) / RECORD
        rel = path.relative_to(HERE).as_posix()
        if not path.is_file() or sha256(path) != pinned.get(rel):
            fail(f"{rel} does not match SHA256SUMS.txt; build with --bundle DIR")


def cmd_build(args: argparse.Namespace) -> None:
    bundle = bundle_dir(args.bundle, required=False)
    evidence = None if bundle is None else load_evidence(bundle)
    if evidence is None:
        check_kept_records()
    source = task_dir(CASES[0])
    for case in CASES:
        target = task_dir(case)
        files = dict(generated_text(case))
        if evidence is not None:
            files[RECORD] = record_text(evidence, case)
        if target != source:
            for rel in SHARED:
                files[rel] = (source / rel).read_text(encoding="utf-8")
        for rel, text in files.items():
            (target / rel).parent.mkdir(parents=True, exist_ok=True)
            (target / rel).write_text(text, encoding="utf-8")
        for rel in ("tests/test.sh", "solution/solve.sh"):
            (target / rel).chmod(0o755)
    check_layout()
    write_manifest()
    kept = "" if evidence is not None else " (record.json files kept)"
    print(f"built {len(CASES)} tasks in {TASKS}{kept}")


def run_grader(task: Path, answer: dict | str | None) -> int:
    """Reward for an answer: a dict, raw JSON text, or None for no file."""
    with tempfile.TemporaryDirectory() as tmp:
        answer_path = Path(tmp) / "answer.json"
        reward_path = Path(tmp) / "reward.txt"
        if answer is not None:
            text = answer if isinstance(answer, str) else json.dumps(answer)
            answer_path.write_text(text, encoding="utf-8")
        command = [
            sys.executable,
            "-I",
            str(task / "tests/grade.py"),
            str(answer_path),
            str(task / "tests/expected.json"),
            str(reward_path),
        ]
        subprocess.run(command, check=True, capture_output=True)
        return int(reward_path.read_text(encoding="utf-8"))


def is_number(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    return math.isfinite(value)


def check_schema(name: str, record: dict) -> int:
    """Check the exact keys and value types of the agent-visible record."""
    if set(record) != AGENT_KEYS:
        fail(f"{name}: unexpected record keys {sorted(record)}")
    for key, keys in SCHEMA.items():
        if not isinstance(record[key], dict) or set(record[key]) != keys:
            fail(f"{name}: unexpected keys in {key}")
    power = record["observable"]["power_w"]
    readings = record["observable"]["surface_readings_c"]
    if not isinstance(power, list) or not isinstance(readings, list):
        fail(f"{name}: observable series are not lists")
    count = len(power)
    if count < 2 or len(readings) != count:
        fail(f"{name}: wrong series length")
    model = dict(record["model"])
    bounds = model.pop("ambient_bounds_c")
    if not isinstance(bounds, list) or len(bounds) != 2:
        fail(f"{name}: ambient_bounds_c is not a pair")
    drift = record["drift_hypothesis"]
    numbers = [*power, *readings, record["sample_period_s"], *model.values()]
    numbers += [*bounds, drift["rate_c_per_sample"]]
    if not all(is_number(v) for v in numbers):
        fail(f"{name}: non-numeric or non-finite value in the record")
    onset = drift["onset_sample"]
    if type(onset) is not int or not 0 <= onset < count - 1:
        fail(f"{name}: invalid drift onset")
    return count


def check_record(case: dict, record: dict, first: dict | None) -> dict:
    name = task_dir(case).name
    count = check_schema(name, record)
    probe = record.pop("ambient_probe")
    if probe is not None:
        if not isinstance(probe, dict) or set(probe) != PROBE_KEYS:
            fail(f"{name}: unexpected probe keys")
        if type(probe["sample"]) is not int or probe["sample"] != count - 1:
            fail(f"{name}: the probe must be at the last sample")
        probe = (probe["reading_c"], probe["error_bound_c"])
    if probe != case["probe"]:
        fail(f"{name}: probe does not match the case")
    if first is not None and record != first:
        fail(f"{name}: record differs from the other tasks beyond the probe")
    return record


def check_files() -> None:
    check_layout()
    present = {p.relative_to(HERE).as_posix(): sha256(p) for p in pinned_files()}
    if read_sums(MANIFEST) != present:
        fail("SHA256SUMS.txt does not match the package files")
    print(f"manifest: {len(present)} files match")
    source = task_dir(CASES[0])
    first = None
    for case in CASES:
        task = task_dir(case)
        for rel in SHARED:
            if (task / rel).read_bytes() != (source / rel).read_bytes():
                fail(f"{task.name}/{rel} differs from {source.name}")
        for rel, text in generated_text(case).items():
            if (task / rel).read_text(encoding="utf-8") != text:
                fail(f"{task.name}/{rel} is not the generated text")
        record = json.loads((task / RECORD).read_text(encoding="utf-8"))
        first = check_record(case, record, first)
        print(f"{task.name}: record, probe and generated files OK")


def check_grader(case: dict, reference: dict) -> None:
    task = task_dir(case)
    ref = reference[task.name]
    scored = (
        ref["healthy_hypothesis"],
        ref["drift_hypothesis"],
        ref["checker_recommended_action"],
    )
    if scored != case["answer"]:
        fail(f"{task.name}: expected.json disagrees with reference_results.json")
    oracle = answer_of(case)
    variants = {
        "healthy_flipped": "healthy_hypothesis",
        "drift_flipped": "drift_hypothesis",
    }
    rewards = {
        "oracle": run_grader(task, oracle),
        "nop": run_grader(task, None),
    }
    for key, field in variants.items():
        flipped = {**oracle, field: FLIP[oracle[field]]}
        rewards[key] = run_grader(task, flipped)
    overclaim = {**oracle, "decision": "confirm_physical_sensor_fault"}
    rewards["physical_fault_claim"] = run_grader(task, overclaim)
    duplicate = '{"decision": "confirm_physical_sensor_fault", '
    rewards["duplicate_decision_key"] = run_grader(
        task, duplicate + json.dumps(oracle)[1:]
    )
    for other in CASES:
        if other is not case:
            key = f"answer_of_{other['slug']}"
            rewards[key] = run_grader(task, answer_of(other))
    wrong = [k for k, v in rewards.items() if v != (1 if k == "oracle" else 0)]
    if wrong:
        fail(f"{task.name}: grader rewards {rewards}")
    print(f"{task.name}: grader {rewards}")


def cmd_check(_: argparse.Namespace) -> None:
    check_files()
    reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
    for case in CASES:
        check_grader(case, reference)
    print("PASS")


def load_checker(bundle: Path):
    path = bundle / "check_430059.py"
    spec = importlib.util.spec_from_file_location("check_430059", path)
    checker = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(checker)
    return checker


def exclusion_gap(checker, base: dict, interval: tuple, offset: Fraction) -> Fraction:
    """Lower bound on how far y[N-1] - offset lies outside the reachable surface range.

    Same backward rate envelope and monotone recurrence as check_430059.evaluate_case.
    A positive value excludes the hypothesis whose final bias is `offset`.
    """
    count, rate, delta = base["count"], base["rate"], base["delta"]
    box_lo, box_hi = base["box"]
    eff_lo, eff_hi = max(box_lo, interval[0]), min(box_hi, interval[1])
    if eff_lo > eff_hi:
        fail("probe interval does not meet the ambient box")
    steps = range(count - 1, -1, -1)
    upper = [min(box_hi, eff_hi + rate * k) for k in steps]
    lower = [max(box_lo, eff_lo - rate * k) for k in steps]
    args = (base["power"], base["model"], base["period"])
    s_hi = checker.surface_bound(upper, *args, math.ceil)[-1] + delta
    s_lo = checker.surface_bound(lower, *args, math.floor)[-1] - delta
    observed = base["readings"][-1] - offset
    return max(observed - s_hi, s_lo - observed)


def probe_interval(checker, base: dict, probe: dict | None) -> tuple | None:
    """Exact ambient interval of the probe, which must be at the last sample."""
    if probe is None:
        return None
    if probe["sample"] != base["count"] - 1:
        fail("the probe must be at the last sample")
    reading = checker.to_fraction(probe["reading_c"])
    bound = checker.to_fraction(probe["error_bound_c"])
    return reading - bound, reading + bound


def check_answer_files(task: Path, case: dict, certified: tuple) -> None:
    """The answer files on disk must hold the certified labels and decision."""
    for rel, text in generated_text(case).items():
        if (task / rel).read_text(encoding="utf-8") != text:
            fail(f"{task.name}/{rel} is not the generated text")
    expected = json.loads((task / "tests/expected.json").read_text(encoding="utf-8"))
    if tuple(expected[field] for field in FIELDS) != certified:
        fail(f"{task.name}: tests/expected.json differs from the certified answer")


def certify_case(checker, base: dict, evidence: dict, case: dict) -> dict:
    task = task_dir(case)
    text = (task / RECORD).read_text(encoding="utf-8")
    if text != record_text(evidence, case):
        fail(f"{task.name}: record.json is not derived from the pinned evidence")
    probe = json.loads(text)["ambient_probe"]
    result = checker.evaluate_case(base, probe)
    status, action = result["status"], result["recommended_action"]
    if action != case["answer"][2]:
        fail(f"{task.name}: checker action {action} differs from expected.json")
    out = {
        "checker_case": case["checker_case"],
        "checker_status": status,
        "checker_recommended_action": action,
    }
    interval = probe_interval(checker, base, probe)
    hypotheses = (
        ("healthy", Fraction(0), base["healthy_ambient"], base["healthy_res"]),
        ("drift", base["final_drift"], base["drift_ambient"], base["drift_res"]),
    )
    for name, offset, witness, residual in hypotheses:
        fits = residual <= base["delta"]
        if interval is not None:
            fits = fits and interval[0] <= witness[-1] <= interval[1]
        if fits:
            out[f"{name}_hypothesis"] = "feasible"
            basis = "witness ambient path fits every reading within "
            basis += f"{checker.fmt_upper_str(residual)} °C"
            if interval is not None:
                basis += " and meets the probe"
            out[f"{name}_basis"] = basis
            continue
        gap = None
        if interval is not None:
            gap = exclusion_gap(checker, base, interval, offset)
        if gap is None or gap <= 0:
            fail(f"{task.name}: {name} hypothesis is neither feasible nor excluded")
        out[f"{name}_hypothesis"] = "excluded"
        gap_text = checker.fmt_lower_str(gap)
        out[f"{name}_basis"] = f"exclusion gap >= {gap_text} °C at the last sample"
    if (out["healthy_hypothesis"], out["drift_hypothesis"]) != case["answer"][:2]:
        fail(f"{task.name}: certified labels {out} differ from expected.json")
    check_answer_files(
        task, case, (out["healthy_hypothesis"], out["drift_hypothesis"], action)
    )
    labels = f"{out['healthy_hypothesis']} / {out['drift_hypothesis']}"
    print(f"{task.name}: {labels} ({status})")
    return out


def cmd_certify(args: argparse.Namespace) -> None:
    bundle = bundle_dir(args.bundle, required=True)
    evidence = load_evidence(bundle)
    checker = load_checker(bundle)
    base = checker.parse_and_verify_base(evidence)
    results = {
        task_dir(case).name: certify_case(checker, base, evidence, case)
        for case in CASES
    }
    text = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    if args.write:
        REFERENCE.write_text(text, encoding="utf-8")
        write_manifest()
        print(f"wrote {REFERENCE.name} and {MANIFEST.name}")
    elif REFERENCE.read_text(encoding="utf-8") != text:
        fail("reference_results.json differs from the certified results")
    print("CERTIFIED")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="offline verification of the packaged tasks")
    build = sub.add_parser("build", help="regenerate the tasks from evidence.json")
    build.add_argument("--bundle", help="the #709 bundle (optional)")
    certify = sub.add_parser("certify", help="recompute the labels")
    certify.add_argument("--bundle", help="the #709 bundle")
    certify.add_argument("--write", action="store_true")
    args = parser.parse_args()
    commands = {"check": cmd_check, "build": cmd_build, "certify": cmd_certify}
    commands[args.command](args)


if __name__ == "__main__":
    main()
