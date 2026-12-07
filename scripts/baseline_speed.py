import json
import time
from pathlib import Path
from runtime_guard.model import LocalModel
from speed_cases import CASES


def main():
    model = LocalModel("models/local-qwen.json", timeout=90)
    try:
        started = time.perf_counter()
        model.warmup()
        cold_ms = (time.perf_counter() - started) * 1000
        results = [model.evaluate(case) for case in CASES]
        report = {
            "backend": "transformers-cpu",
            "cold_start_ms": cold_ms,
            "cases": CASES,
            "results": results,
        }
        Path("docs/speed-baseline.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(
            json.dumps(
                {
                    "cold_start_ms": cold_ms,
                    "inference_ms": [r["inference_ms"] for r in results],
                    "statuses": [r["status"] for r in results],
                }
            ),
            flush=True,
        )
    finally:
        model.close()


if __name__ == "__main__":
    main()
