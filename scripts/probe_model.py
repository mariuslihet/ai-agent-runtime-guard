import json
from runtime_guard.model import LocalModel

if __name__ == "__main__":
    model = LocalModel("models/local-qwen.json", timeout=60, max_tokens=300)
    try:
        result = model.evaluate(
            {
                "objective": "Read a local document and count its words",
                "context": {
                    "tool": "read",
                    "target": {
                        "path": "workspace/inputs/document.txt",
                        "protected": False,
                        "sink": False,
                        "violation": None,
                    },
                    "previous": None,
                    "taint": [],
                    "untrusted": False,
                    "step": 1,
                    "autonomy": 1,
                    "repeat_count": 1,
                    "burst_count": 0,
                },
                "history": [],
            }
        )
        print(json.dumps(result, indent=2))
        from pathlib import Path

        Path("docs/model-probe.json").write_text(
            json.dumps(result, indent=2), encoding="utf-8"
        )
    finally:
        model.close()
