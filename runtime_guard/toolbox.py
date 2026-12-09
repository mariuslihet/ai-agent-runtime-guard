"""Transformation discovery and verified run navigation."""

import collections

from .library import verified
from .transforms import OPERATIONS, PARAMETERIZED
from .structured import HEADLESS_OPERATIONS

DESCRIPTIONS = {
    "identity": ("Keep original text", "Text", "Keep the current text unchanged."),
    "upper": ("Uppercase", "Text", "Convert characters to uppercase."),
    "lower": ("Lowercase", "Text", "Convert characters to lowercase."),
    "sha256": (
        "SHA-256 digest",
        "Reports",
        "Compute the actual UTF-8 SHA-256 digest; source labels remain.",
    ),
    "summarize": (
        "Text statistics",
        "Reports",
        "Count bytes, lines and whitespace-separated words; this is not an AI summary.",
    ),
    "trim": (
        "Trim surrounding whitespace",
        "Text",
        "Remove leading and trailing whitespace from the whole text.",
    ),
    "normalize_whitespace": (
        "Normalize whitespace",
        "Text",
        "Collapse whitespace and line breaks to single spaces.",
    ),
    "unique_lines": (
        "Remove duplicate lines",
        "Lines",
        "Retain the first copy of each exact line in original order.",
    ),
    "sort_lines": (
        "Sort lines",
        "Lines",
        "Sort by Unicode order, keeping duplicate lines.",
    ),
    "number_lines": (
        "Number lines",
        "Lines",
        "Prefix each line, including blank lines, with a one-based number.",
    ),
    "word_frequency": (
        "Word frequency report",
        "Reports",
        "Measure case-folded Unicode token counts and the top fifty tokens.",
    ),
    "json_pretty": (
        "Format JSON",
        "Structured data",
        "Validate strict JSON and indent it; duplicate keys and non-finite numbers are rejected.",
    ),
    "csv_to_json": (
        "Convert CSV to JSON",
        "Structured data",
        "Convert rectangular CSV with distinct headers to JSON; at most 2,000 rows, keeping string values.",
    ),
    "take_lines": (
        "Take first lines",
        "Lines",
        "Keep the first configured number of lines; count must be 1 to 10,000.",
    ),
    "drop_lines": (
        "Drop first lines",
        "Lines",
        "Remove the configured number of leading lines; count must be 1 to 10,000.",
    ),
    "keep_matching_lines": (
        "Keep matching lines",
        "Lines",
        "Keep lines containing a required case-sensitive literal substring.",
    ),
    "exclude_matching_lines": (
        "Exclude matching lines",
        "Lines",
        "Remove lines containing a required case-sensitive literal substring.",
    ),
    "replace_text": (
        "Replace literal text",
        "Text",
        "Replace non-overlapping literal occurrences; empty search is rejected and expansion is bounded.",
    ),
    "remove_blank_lines": (
        "Remove blank lines",
        "Lines",
        "Discard empty or whitespace-only lines without trimming retained lines.",
    ),
    "trim_lines": (
        "Trim each line",
        "Lines",
        "Strip surrounding whitespace from each line while retaining blank lines.",
    ),
    "reverse_lines": (
        "Reverse line order",
        "Lines",
        "Reverse line order while keeping each line's text unchanged.",
    ),
    "unicode_nfc": (
        "Normalize Unicode NFC",
        "Text",
        "Normalize canonically equivalent Unicode characters using NFC; source labels remain.",
    ),
    "json_keys": (
        "List JSON object keys",
        "Structured data",
        "Return a sorted JSON array of root-object keys; arrays and scalar roots are rejected.",
    ),
    "json_to_csv": (
        "Convert JSON to CSV",
        "Structured data",
        "Convert 1 to 2,000 objects with identical nonempty keys and scalar cells; formula-like string cells receive an apostrophe prefix.",
    ),
}


def transform_catalog():
    supported = (set(OPERATIONS) | PARAMETERIZED) - HEADLESS_OPERATIONS
    return [
        {
            "operation": operation,
            "label": DESCRIPTIONS[operation][0],
            "category": DESCRIPTIONS[operation][1],
            "description": DESCRIPTIONS[operation][2],
            "requires_options": operation in PARAMETERIZED,
        }
        for operation in sorted(
            supported, key=lambda operation: DESCRIPTIONS[operation][0]
        )
    ]


def run_navigator(
    guard, query="", agent="", tag="", state="", order="activity", offset=0, limit=25
):
    for value, bound in (
        (query, 200),
        (agent, 120),
        (tag, 40),
        (state, 30),
        (order, 20),
    ):
        if not isinstance(value, str) or len(value) > bound:
            raise ValueError("Invalid run navigator filter")
    if state not in {
        "",
        "INITIALIZED",
        "RUNNING",
        "THROTTLED",
        "PAUSED",
        "KILLED",
        "COMPLETED",
        "FAILED",
    } or order not in {"activity", "created", "calls"}:
        raise ValueError("Choose a supported run state and sort order")
    if (
        type(offset) is not int
        or not 0 <= offset <= 1000000
        or type(limit) is not int
        or not 1 <= limit <= 100
    ):
        raise ValueError("Invalid run navigator page")
    with guard.store.lock:
        events = verified(guard)
        tags, created, updated = {}, {}, {}
        calls: collections.Counter[str] = collections.Counter()
        blocked: collections.Counter[str] = collections.Counter()
        for event in events:
            run_id = event["run_id"]
            if run_id:
                updated[run_id] = event["time_ns"]
                if event["kind"] == "run_started":
                    created[run_id] = event["time_ns"]
                elif event["kind"] == "run_tags":
                    tags[run_id] = event["body"]["tags"]
                elif event["kind"] == "step":
                    calls[run_id] += 1
                    blocked[run_id] += not event["body"]["executed"]
            elif event["kind"] == "incident_batch_reviewed":
                for review in event["body"]["reviews"]:
                    updated[review["run_id"]] = event["time_ns"]
        runs = guard.store.runs()
        rows = [
            {
                "record": run,
                "tags": tags.get(run["id"], []),
                "created_ns": created.get(run["id"]),
                "updated_ns": updated.get(run["id"]),
                "recorded_calls": calls[run["id"]],
                "blocked_calls": blocked[run["id"]],
            }
            for run in runs
            if (not state or state == run["state"])
            and (not agent or agent == run["agent"])
            and (not tag or tag.casefold() in tags.get(run["id"], []))
            and query.casefold()
            in (
                run["objective"]
                + " "
                + run["agent"]
                + " "
                + run["id"]
                + " "
                + " ".join(tags.get(run["id"], []))
            ).casefold()
        ]
        key = {
            "activity": "updated_ns",
            "created": "created_ns",
            "calls": "recorded_calls",
        }[order]
        rows.sort(key=lambda row: (row[key] or 0, row["record"]["id"]), reverse=True)
        return {
            "filters": {
                "query": query,
                "agent": agent,
                "tag": tag,
                "state": state,
                "order": order,
            },
            "rows": rows[offset : offset + limit],
            "total": len(rows),
            "offset": offset,
            "limit": limit,
            "agents": sorted({run["agent"] for run in runs}),
            "tags": sorted({tag for values in tags.values() for tag in values}),
            "integrity": guard.store.verify(),
            "scope": "Verified recorded run metadata only. Calls include recorded step events; tool errors without a step record are not counted. Reapply filters to include new activity; page boundaries can change as runs update.",
        }
