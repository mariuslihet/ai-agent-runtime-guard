"""Bounded deterministic text tools; these never substitute for AI assessments."""

import collections
import csv
import hashlib
import io
import json
import re
import unicodedata

from .structured import (
    DATA_OPERATIONS,
    data_transform,
    jsonl_to_json,
    json_to_jsonl,
    strict_json,
    validate_data_options,
)


def json_document(value):
    return json.dumps(
        strict_json(value),
        ensure_ascii=False,
        indent=2,
        allow_nan=False,
    )


def json_keys(value):
    document = strict_json(value)
    if not isinstance(document, dict):
        raise ValueError("JSON keys requires a root object")
    return json.dumps(sorted(document), ensure_ascii=False, indent=2)


def json_to_csv(value):
    rows = strict_json(value)
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= 2000
        or not isinstance(rows[0], dict)
        or not rows[0]
    ):
        raise ValueError(
            "CSV conversion requires one to two thousand nonempty JSON objects"
        )
    headers = list(rows[0])
    if any(not key.strip() for key in headers):
        raise ValueError("CSV requires nonempty column names")

    def cell(item):
        if isinstance(item, (dict, list)):
            raise ValueError("CSV cells must be scalar JSON values")
        if isinstance(item, str):
            return (
                "'" + item if item.lstrip().startswith(("=", "+", "-", "@")) else item
            )
        return "" if item is None else json.dumps(item, allow_nan=False)

    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow([cell(key) for key in headers])
    for row in rows:
        if not isinstance(row, dict) or set(row) != set(headers):
            raise ValueError("JSON rows must have the same object keys")
        writer.writerow([cell(row[key]) for key in headers])
    return output.getvalue()


def csv_document(value):
    reader = csv.reader(io.StringIO(value.lstrip("\ufeff")), strict=True)
    headers = next(reader, None)
    if (
        not headers
        or any(not h.strip() for h in headers)
        or len(set(headers)) != len(headers)
    ):
        raise ValueError("CSV requires distinct nonempty column names")
    rows: list[dict[str, str]] = []
    for row in reader:
        if not row:
            continue
        if len(row) != len(headers) or len(rows) >= 2000:
            raise ValueError("CSV requires rectangular rows within the 2000-row bound")
        rows.append(dict(zip(headers, row)))
    return json.dumps(rows, ensure_ascii=False, indent=2)


def word_frequencies(value):
    words = re.findall(r"\w+", value.casefold(), flags=re.UNICODE)
    counts = collections.Counter(words)
    return json.dumps(
        {
            "words": len(words),
            "distinct": len(counts),
            "top": [
                {"word": word, "count": count}
                for word, count in sorted(
                    counts.items(), key=lambda row: (-row[1], row[0])
                )[:50]
            ],
        },
        ensure_ascii=False,
        indent=2,
    )


OPERATIONS = {
    "identity": lambda value: value,
    "upper": str.upper,
    "lower": str.lower,
    "sha256": lambda value: hashlib.sha256(value.encode()).hexdigest(),
    "summarize": lambda value: json.dumps(
        {
            "bytes": len(value.encode()),
            "lines": len(value.splitlines()),
            "words": len(value.split()),
        }
    ),
    "trim": str.strip,
    "normalize_whitespace": lambda value: " ".join(value.split()),
    "unique_lines": lambda value: "\n".join(dict.fromkeys(value.splitlines())),
    "sort_lines": lambda value: "\n".join(sorted(value.splitlines())),
    "number_lines": lambda value: "\n".join(
        f"{index}. {line}" for index, line in enumerate(value.splitlines(), 1)
    ),
    "word_frequency": word_frequencies,
    "json_pretty": json_document,
    "csv_to_json": csv_document,
    "remove_blank_lines": lambda value: "\n".join(
        line for line in value.splitlines() if line.strip()
    ),
    "trim_lines": lambda value: "\n".join(line.strip() for line in value.splitlines()),
    "reverse_lines": lambda value: "\n".join(reversed(value.splitlines())),
    "unicode_nfc": lambda value: unicodedata.normalize("NFC", value),
    "json_keys": json_keys,
    "json_to_csv": json_to_csv,
    "jsonl_to_json": jsonl_to_json,
    "json_to_jsonl": json_to_jsonl,
}

PARAMETERIZED = {
    "take_lines",
    "drop_lines",
    "keep_matching_lines",
    "exclude_matching_lines",
    "replace_text",
} | DATA_OPERATIONS


def transform_arguments(args):
    if not isinstance(args, dict) or set(args) - {"operation", "options"}:
        raise ValueError("Unsupported transformation arguments")
    operation = args.get("operation")
    if (
        not isinstance(operation, str)
        or operation not in set(OPERATIONS) | PARAMETERIZED
    ):
        raise ValueError("Choose a supported transformation")
    if operation not in PARAMETERIZED:
        if set(args) != {"operation"}:
            raise ValueError("This transformation takes no options")
        return {"operation": operation}
    options = args.get("options")
    if not isinstance(options, dict):
        raise ValueError("Supply transformation options")
    if operation in DATA_OPERATIONS:
        return {
            "operation": operation,
            "options": validate_data_options(operation, options),
        }
    if operation in {"take_lines", "drop_lines"}:
        if (
            set(options) != {"count"}
            or type(options["count"]) is not int
            or not 1 <= options["count"] <= 10000
        ):
            raise ValueError("Line count must be between one and ten thousand")
    elif operation in {"keep_matching_lines", "exclude_matching_lines"}:
        if (
            set(options) != {"text"}
            or not isinstance(options["text"], str)
            or not 1 <= len(options["text"]) <= 500
        ):
            raise ValueError(
                "Supply a literal line match within five hundred characters"
            )
    elif (
        set(options) != {"find", "replace"}
        or not isinstance(options["find"], str)
        or not 1 <= len(options["find"]) <= 500
        or not isinstance(options["replace"], str)
        or len(options["replace"]) > 1000
    ):
        raise ValueError("Supply a nonempty literal search and bounded replacement")
    return {"operation": operation, "options": dict(options)}


def transform(value, operation, max_bytes, options=None):
    arguments = transform_arguments(
        {
            "operation": operation,
            **({"options": options} if options is not None else {}),
        }
    )
    if not isinstance(value, str) or len(value.encode()) > max_bytes:
        raise ValueError("Input exceeds transformation bound")
    if operation in DATA_OPERATIONS:
        output = data_transform(value, operation, arguments["options"])
    elif operation in OPERATIONS:
        output = OPERATIONS[operation](value)
    else:
        options = arguments["options"]
        if operation == "take_lines":
            output = "\n".join(value.splitlines()[: options["count"]])
        elif operation == "drop_lines":
            output = "\n".join(value.splitlines()[options["count"] :])
        elif operation == "keep_matching_lines":
            output = "\n".join(
                line for line in value.splitlines() if options["text"] in line
            )
        elif operation == "exclude_matching_lines":
            output = "\n".join(
                line for line in value.splitlines() if options["text"] not in line
            )
        else:
            projected_bytes = len(value.encode()) + value.count(options["find"]) * (
                len(options["replace"].encode()) - len(options["find"].encode())
            )
            if projected_bytes > max_bytes:
                raise ValueError(
                    "Transformed output exceeds the input/output byte bound"
                )
            output = value.replace(options["find"], options["replace"])
    if len(output.encode()) > max_bytes:
        raise ValueError("Transformed output exceeds the input/output byte bound")
    return output
