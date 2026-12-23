"""One job with one downloaded ModelTrace version, in a process of its own. argv: its directory. JSON in and out."""
import json
import random
import sys
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root))
out, sys.stdout = sys.stdout, sys.stderr  # whatever upstream prints is not the answer

import fingerprint  # noqa: E402

bank = fingerprint.load_bank(root / "data" / "unified_bank.json")


def challenges():
    return {"models": [m["id"] for m in bank["models"]],
            "challenges": [{"prompt": c["prompt"], "expected_count": c["expected_count"]}
                           for c in fingerprint.generate_challenges(3)]}


def analyze(answers):
    try:
        result = fingerprint.analyze_global_outputs(answers, bank)
    except ValueError:  # no answer holds enough numbers, for example when the model declines in words
        return {"accepted": None, "used": 0, "top": []}
    return {"accepted": result["accepted_model"], "used": result["used_outputs"],
            "top": [[r["model"], round(r["probability"] * 100)] for r in result["results"][:3]]}


def selftest():
    """The version's own samples must come out right before it replaces the one in use."""
    samples = {}
    for line in (root / "data" / "gpt_reference.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("strict_valid") and row.get("text"):
            samples.setdefault(row["source"], []).append({"text": row["text"], "expected_count": row["requested_count"]})
    pick = random.Random(1)
    tests = [(model, pick.sample(rows, 3)) for model, rows in samples.items() if len(rows) >= 3 for _ in range(2)]
    right = sum(analyze(rows)["accepted"] == model for model, rows in tests)
    if len(tests) < 10 or right < len(tests) * .85:
        raise SystemExit(f"self-test: {right} of {len(tests)} right")
    return challenges()


job = json.load(sys.stdin)
json.dump(analyze(job["answers"]) if job["do"] == "analyze" else {"challenges": challenges, "selftest": selftest}[job["do"]](), out)
