from __future__ import annotations

import argparse
import json
from typing import Any

from ai.analytics_engine import run_analytics_job as run_ai_analytics_job
from utils.jsonify import jsonify

def run_analytics_job(batch_size: int = 25, max_prospects: int = 100) -> dict[str, Any]:
    result = run_ai_analytics_job(batch_size=batch_size, max_prospects=max_prospects)
    return jsonify(result)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the manual outreach analytics job.")
    parser.add_argument("--batch-size", type=int, default=25, help="Number of prospects to process per batch.")
    parser.add_argument("--max-prospects", type=int, default=100, help="Maximum number of prospects to analyze.")
    args = parser.parse_args(argv)

    try:
        result = run_analytics_job(batch_size=args.batch_size, max_prospects=args.max_prospects)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, indent=2, sort_keys=True))
        return 1

    print(json.dumps({"ok": True, **result}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
