"""Grade /app/answer.json for one SDTS run 430059 sensor drift task (issue #709)."""

import json
import sys
from pathlib import Path

FIELDS = ("healthy_hypothesis", "drift_hypothesis", "decision")


def unique_keys(pairs: list) -> dict:
    keys = [key for key, _ in pairs]
    if len(keys) != len(set(keys)):
        message = "duplicate keys in a JSON object"
        raise ValueError(message)
    return dict(pairs)


def grade(answer_path: str, expected_path: str) -> tuple[int, str]:
    expected = json.loads(Path(expected_path).read_text(encoding="utf-8"))
    try:
        text = Path(answer_path).read_text(encoding="utf-8")
        answer = json.loads(text, object_pairs_hook=unique_keys)
    except (OSError, ValueError) as exc:
        return 0, f"no valid answer file: {exc}"
    if not isinstance(answer, dict):
        return 0, "answer is not a JSON object"
    wrong = [
        field
        for field in FIELDS
        if str(answer.get(field, "")).strip().lower() != expected[field]
    ]
    if wrong:
        return 0, "wrong or missing: " + ", ".join(wrong)
    return 1, "all fields match"


def main() -> int:
    answer_path, expected_path, reward_path = sys.argv[1:4]
    score, detail = grade(answer_path, expected_path)
    Path(reward_path).write_text(f"{score}\n", encoding="utf-8")
    print(f"reward={score} ({detail})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
