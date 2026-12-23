"""Reopen exact CSV versions and compare rows with an independent fixture."""
import csv
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.aggregation import aggregate
from examples.runtime_trace import selected_version

HEADER = ("entity", "duration", "events")
EXPECTED = {"X": (5, 3), "Y": (None, 1)}


def generate(root):
    rows = aggregate([("X", -1, 2), ("X", 3, 6)],
                     [("X", 0), ("X", 2), ("X", 4), ("Y", 4), ("X", 6)], 0, 6)
    for version in ("v1", "v2"):
        path = root / version / "report.csv"
        path.parent.mkdir()
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER)
            for key, hours, count in rows:
                # A deliberate regression: missing time converted to zero.
                value = (hours or 0) if version == "v1" else hours
                writer.writerow((key, value, count))
        yield version, path


@dataclass(frozen=True)
class Audit:
    version: str
    errors: tuple[str, ...]


def inspect(versions, version, readable, expected):
    path = selected_version(versions, version, readable)
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            records = csv.reader(stream, strict=True)
            return inspect_rows(records, version, expected)
    except FileNotFoundError:
        return Audit(version, ("file missing",))
    except UnicodeDecodeError as error:
        return Audit(version, (f"invalid UTF-8: {error.reason}",))
    except csv.Error as error:
        return Audit(version, (f"invalid CSV at line {records.line_num}: {error}",))


def inspect_rows(records, version, expected):
    errors = []
    seen = set()
    if tuple(next(records, ())) != HEADER:
        return Audit(version, ("header",))
    for n, row in enumerate(records, 2):
        if len(row) != 3:
            errors.append(f"row {n}: width")
            continue
        key, *values = row
        if key in seen:
            errors.append(f"row {n}: duplicate")
        seen.add(key)
        if key not in expected:
            errors.append(f"row {n}: unexpected entity")
            continue
        for column, value, target in zip(HEADER[1:], values, expected[key]):
            if value != ("" if target is None else str(target)):
                errors.append(f"{key}.{column}")
    errors.extend(f"missing {key}" for key in sorted(expected.keys() - seen))
    return Audit(version, tuple(errors))


def quality(pairs):
    """None for revision means no attempt. Record an absent attempted file as a failed Audit."""
    first_ok = attempted = repaired = 0
    for first, revision in pairs:
        first_ok += first is not None and not first.errors
        if revision is not None:
            attempted += 1
            repaired += not revision.errors
    return {"first_pass": first_ok / len(pairs) if pairs else None,
            "repair_pass": repaired / attempted if attempted else None}


if __name__ == "__main__":
    with TemporaryDirectory() as tmp:
        files = dict(generate(Path(tmp)))
        initial, fixed = [inspect(files, key, set(files), EXPECTED) for key in files]
        print(initial, fixed)
        print(quality([(initial, fixed), (fixed, None), (None, None)]))
