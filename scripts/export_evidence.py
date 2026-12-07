"""Export existing recorded inference. This script never generates a substitute answer."""

import json
import sqlite3
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    connection = sqlite3.connect(
        f"file:{(root / 'data/runtime.sqlite').as_posix()}?mode=ro", uri=True
    )
    try:
        runs = [
            json.loads(row[0])
            for row in connection.execute("SELECT body FROM runs ORDER BY rowid DESC")
        ]
        for run in runs:
            events = [
                json.loads(row[0])
                for row in connection.execute(
                    "SELECT body FROM events WHERE run_id=? ORDER BY seq", (run["id"],)
                )
            ]
            steps = [e["body"] for e in events if e["kind"] == "step"]
            if steps and all(s.get("ai", {}).get("status") == "scored" for s in steps):
                result = {
                    "source": "Actual live dashboard execution; exported from the local SQLite store",
                    "run": run,
                    "steps": steps,
                }
                target = root / "docs/live-model-run.json"
                target.write_text(json.dumps(result, indent=2), encoding="utf-8")
                print(
                    json.dumps(
                        {
                            "exported": str(target),
                            "steps": len(steps),
                            "distinct_analyses": len(
                                {s["ai"]["analysis"] for s in steps}
                            ),
                        }
                    )
                )
                return
        raise RuntimeError("No complete actual model-scored run exists")
    finally:
        connection.close()


if __name__ == "__main__":
    main()
