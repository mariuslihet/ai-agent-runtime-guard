import json
import time
from pathlib import Path
from runtime_guard.gpu_model import GPUModel
from speed_cases import CASES


def main():
    model = GPUModel("models/local-gpu.json", timeout=30)
    try:
        started = time.perf_counter()
        metadata = model.warmup()
        cold_ms = (time.perf_counter() - started) * 1000
        results = []
        for case in CASES + CASES:
            result = model.evaluate(case)
            results.append(result)
            print(
                json.dumps(
                    {
                        "status": result["status"],
                        "ms": result["inference_ms"],
                        "first_token_ms": result.get("first_token_ms"),
                        "device": metadata["device"],
                        "action": result["action"],
                    }
                ),
                flush=True,
            )
        report = {
            "backend": "llama-cuda",
            "cold_start_ms": cold_ms,
            "metadata": metadata,
            "cases": CASES + CASES,
            "results": results,
        }
        Path("docs/speed-gpu.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print("GPU evidence saved", flush=True)
    finally:
        model.close()


if __name__ == "__main__":
    main()
