"""Offline JSON boundary. Do not include the rejected payload in diagnostics."""

import json
from pathlib import Path
import sys

from pydantic import ValidationError

from . import record_schema, validate_bundle, validate_record


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON property")
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("non-finite number in JSON")


def check_file(path: Path) -> int:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_object,
                          parse_constant=reject_constant)
    except (ValueError, OSError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2

    try:
        if isinstance(data, list):
            records = validate_bundle(data)
            print(f"OK: {len(records)} records, links checked")
        else:
            result = validate_record(data)
            print(f"OK: {result.record_type} schema {result.schema_version}")
        return 0
    except ValidationError as exc:
        for issue in exc.errors(include_input=False, include_context=False):
            location = ".".join(map(str, issue["loc"])) or "record"
            print(f"{location}: {issue['type']}", file=sys.stderr)
    except ValueError as exc:
        print(f"Invalid bundle: {exc}", file=sys.stderr)
    return 1


def print_schema() -> int:
    print(json.dumps(record_schema(), indent=2, ensure_ascii=False))
    return 0
