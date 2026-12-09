"""Bounded structured-data operations for file-backed application pipelines."""

import json
import math
import re


def strict_json(value):
    def object_pairs(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("Duplicate JSON object key")
            result[key] = item
        return result

    def invalid_constant(value):
        raise ValueError("Nonstandard JSON number")

    def finite_float(value):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("Non-finite JSON number")
        return number

    return json.loads(
        value,
        object_pairs_hook=object_pairs,
        parse_constant=invalid_constant,
        parse_float=finite_float,
    )


def rows(value):
    value = strict_json(value)
    if (
        not isinstance(value, list)
        or len(value) > 2000
        or any(not isinstance(row, dict) for row in value)
    ):
        raise ValueError("Expected at most two thousand JSON object rows")
    return value


def jsonl_to_json(value):
    result: list[dict] = []
    for line in value.split("\n"):
        if not line.strip():
            continue
        row = strict_json(line)
        if not isinstance(row, dict) or len(result) >= 2000:
            raise ValueError("JSON Lines requires at most two thousand object records")
        result.append(row)
    return json.dumps(result, ensure_ascii=False, indent=2)


def json_to_jsonl(value):
    return "\n".join(
        json.dumps(row, ensure_ascii=False, separators=(",", ":"))
        for row in rows(value)
    )


DATA_OPERATIONS = {"json_pointer", "json_project", "json_filter", "json_assert"}
HEADLESS_OPERATIONS = DATA_OPERATIONS | {"jsonl_to_json", "json_to_jsonl"}
TYPES = {"string", "number", "integer", "boolean", "null", "array", "object"}


def field_name(value):
    return isinstance(value, str) and 1 <= len(value) <= 100


def validate_data_options(operation, options):
    if not isinstance(options, dict):
        raise ValueError("Structured operations require options")
    if operation == "json_pointer":
        pointer = options.get("pointer")
        if (
            set(options) != {"pointer"}
            or not isinstance(pointer, str)
            or len(pointer) > 1000
            or pointer
            and not pointer.startswith("/")
            or isinstance(pointer, str)
            and re.search(r"~(?![01])", pointer)
        ):
            raise ValueError(
                "Provide an empty root path or slash path with ~0 and ~1 escapes"
            )
    elif operation == "json_project":
        fields = options.get("fields")
        if (
            set(options) != {"fields"}
            or not isinstance(fields, list)
            or not 1 <= len(fields) <= 30
            or any(not field_name(field) for field in fields)
            or len(set(fields)) != len(fields)
        ):
            raise ValueError("Projection requires one to thirty distinct field names")
    elif operation == "json_filter":
        equal = options.get("equals")
        if (
            set(options) != {"field", "equals"}
            or not field_name(options.get("field"))
            or not (equal is None or type(equal) in {str, int, float, bool})
            or isinstance(equal, str)
            and len(equal) > 500
            or type(equal) is float
            and not math.isfinite(equal)
        ):
            raise ValueError(
                "Filter requires a field name and bounded scalar equality value"
            )
    elif operation == "json_assert":
        required, types = options.get("required"), options.get("types")
        if (
            set(options) != {"required", "types"}
            or not isinstance(required, list)
            or len(required) > 30
            or any(not field_name(field) for field in required)
            or len(set(required)) != len(required)
            or not isinstance(types, dict)
            or len(types) > 30
            or not (required or types)
            or any(
                not field_name(key) or not isinstance(value, str) or value not in TYPES
                for key, value in types.items()
            )
        ):
            raise ValueError(
                "Assertion requires required-field names and supported field types"
            )
    else:
        raise ValueError("Unknown structured operation")
    # Copy nested options so caller mutation cannot change a normalized plan.
    return strict_json(json.dumps(options, allow_nan=False))


def type_matches(value, name):
    return {
        "string": lambda: isinstance(value, str),
        "number": lambda: type(value) in {int, float},
        "integer": lambda: type(value) is int,
        "boolean": lambda: type(value) is bool,
        "null": lambda: value is None,
        "array": lambda: isinstance(value, list),
        "object": lambda: isinstance(value, dict),
    }[name]()


def data_transform(value, operation, options):
    if operation == "json_pointer":
        result = strict_json(value)
        for part in options["pointer"].split("/")[1:] if options["pointer"] else []:
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(result, dict) and part in result:
                result = result[part]
            elif (
                isinstance(result, list)
                and re.fullmatch(r"0|[1-9][0-9]*", part)
                and len(part) < 10
                and int(part) < len(result)
            ):
                result = result[int(part)]
            else:
                raise ValueError("JSON extraction path does not exist")
    else:
        result = rows(value)
        if operation == "json_project":
            if any(field not in row for row in result for field in options["fields"]):
                raise ValueError("Projected field is missing")
            result = [
                {field: row[field] for field in options["fields"]} for row in result
            ]
        elif operation == "json_filter":
            if any(options["field"] not in row for row in result):
                raise ValueError("Filtered field is missing")
            equal = options["equals"]
            result = [
                row
                for row in result
                if row[options["field"]] == equal
                and (type(row[options["field"]]) is bool) == (type(equal) is bool)
            ]
        else:
            for row in result:
                if any(field not in row for field in options["required"]):
                    raise ValueError("Required field is missing")
                if any(
                    field not in row or not type_matches(row[field], name)
                    for field, name in options["types"].items()
                ):
                    raise ValueError("Field type assertion failed")
    return json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False)
