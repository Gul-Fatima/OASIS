#!/usr/bin/env python3
"""
OASIS CI regression MVP demo.

Smallest believable demo of the "Energy Regression and Optimization Tracking
in CI/CD" direction, built on top of the existing detection pipeline.

It does three things:

1. Captures a baseline snapshot for a Python file (detections only for now).
2. Reads a second "changed" version of the same file.
3. Compares the changed version against the baseline and prints a
   PR-style verdict.

This is intentionally detection-first. Energy measurement is possible in
OASIS, but a real measured regression demo needs a project you are willing
to execute on this machine, so the first cut uses detection deltas +
the existing decision-threshold logic.

Usage examples:

    # full demo against the bundled sample files
    python deployments/demo_ci_regression.py

    # custom baseline capture
    python deployments/demo_ci_regression.py --capture samples/current.py

    # compare an existing file against its stored baseline
    python deployments/demo_ci_regression.py --compare samples/changed.py

The demo artifacts live in results/:
    results/baseline_snapshots.json   baseline store
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modules.code_understanding.language_config import get_language_config_manager
from modules.code_understanding.parser import parse_code
from modules.energy_detection.detector import detect_smells
from modules.optimization_decision import (
    compare_file_to_baseline,
    get_baseline,
    list_snapshots,
    store_baseline,
)


def detect_file(path: Path) -> dict:
    """Run the existing detection pipeline on one file."""
    source = path.read_text(encoding="utf-8")
    manager = get_language_config_manager()
    language = manager.detect_language_from_filename(path.name) or "python"
    state = parse_code(source, path=str(path), language=language)
    detections = detect_smells(state, source, language)
    return {
        "language": language,
        "line_count": len(source.splitlines()),
        "detections": [d for d in detections if d.get("category_id") != "C0"],
    }


def snapshot_summary(detections: list[dict]) -> dict:
    """Smallest comparable summary of a detection run."""
    by_sub = {}
    for d in detections:
        key = d.get("subcategory_id") or d.get("category_id")
        by_sub[key] = by_sub.get(key, 0) + 1
    return {
        "detection_count": len(detections),
        "by_subcategory": by_sub,
    }


def print_baseline(label: str, snapshot: dict) -> None:
    print()
    print(f"--- {label} ---")
    print(json.dumps(snapshot, indent=2, default=str))


def pr_message(result: dict) -> str:
    lines = [f"File: `{result['file_path']}`", f"Verdict: {result['verdict']}"]
    if result.get("measured_improvement_percent") is not None:
        lines.append(
            f"Measured energy vs baseline: {result['measured_improvement_percent']:+.2f}%"
        )
    for note in result.get("notes") or []:
        lines.append(f"- {note}")
    if result.get("relevant_strategies"):
        lines.append("Relevant OKEB strategies:")
        for s in result["relevant_strategies"][:5]:
            rule_id = s.get("rule_id") or s.get("subcategory_id")
            where = ""
            if s.get("line"):
                where = f" (line {s['line']}"
                where += f", {s['function']})" if s.get("function") else ")"
            lines.append(f"- {rule_id}{where}: {s.get('strategy') or rule_id}")
        if len(result["relevant_strategies"]) > 5:
            lines.append(f"- ...plus {len(result['relevant_strategies']) - 5} more")
    return "\n".join(lines)


def cmd_capture(path: Path, note: str | None) -> None:
    info = detect_file(path)
    summary = snapshot_summary(info["detections"])
    snapshot = store_baseline(
        file_path=str(path),
        baseline_summary=summary,
        baseline_detections=info["detections"],
        baseline_command=None,
        note=note,
    )
    print()
    print(f"Captured baseline for: {path}")
    print(f"Language: {info['language']}")
    print(f"Detections: {len(info['detections'])}")
    print_baseline("Stored baseline snapshot", snapshot.to_dict())


def _detection_line(detection: dict) -> int | None:
    if detection.get("line") is not None:
        return detection["line"]
    location = detection.get("location")
    if isinstance(location, dict):
        return location.get("line")
    return None


def _detection_function(detection: dict) -> str | None:
    location = detection.get("location")
    if isinstance(location, dict):
        return location.get("function")
    return None


def _detections_by_key(detections: list[dict]) -> dict:
    """Map comparable detection keys back to their full records."""
    out = {}
    for d in detections:
        key = (d.get("rule_id") or d.get("subcategory_id"), _detection_line(d))
        out.setdefault(key, d)
    return out


def _label(detection: dict) -> str:
    rule_id = detection.get("rule_id") or detection.get("subcategory_id") or "unknown"
    line = _detection_line(detection)
    function = _detection_function(detection)
    loc = f"line {line}" if line else "unlocated"
    if function:
        loc += f" in {function}()"
    return f"{rule_id} @ {loc}"


def cmd_compare(path: Path, compare_as: Path | None = None) -> None:
    current = detect_file(path)
    result = compare_file_to_baseline(
        file_path=str(compare_as or path),
        current_summary=snapshot_summary(current["detections"]),
        current_detections=current["detections"],
        measured_improvement_percent=None,
    )
    payload = result.to_dict()
    print()
    print(f"Comparing: {path} (as {compare_as or path})")
    print(pr_message(payload))

    baseline = payload.get("baseline")
    if isinstance(baseline, dict):
        print()
        print("Baseline detections:", len(baseline.get("baseline_detections") or []))
        print("Current detections:", len(payload.get("current_detections") or []))

    old = _detections_by_key(baseline.get("baseline_detections") or [])
    new = _detections_by_key(payload.get("current_detections") or [])

    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    if added:
        print()
        print(f"New vs baseline ({len(added)}):")
        for key in added:
            print(f"  + {_label(new[key])}")
    if removed:
        print()
        print(f"Resolved vs baseline ({len(removed)}):")
        for key in removed:
            print(f"  - {_label(old[key])}")


def cmd_list() -> None:
    rows = list_snapshots()
    print()
    print(f"Stored baselines: {len(rows)}")
    if not rows:
        return
    for row in rows:
        print(
            f"- {row.get('file_path')} "
            f"({row.get('snapshot_at')}, "
            f"{len(row.get('baseline_detections') or [])} detections)"
        )


def resolve_sample(name: str) -> Path:
    candidate = ROOT / "samples" / name
    if candidate.exists():
        return candidate
    candidate = ROOT / "deployments" / "samples" / name
    if candidate.exists():
        return candidate
    raise FileNotFoundError(f"Sample file not found: {name}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="OASIS CI regression MVP demo."
    )
    parser.add_argument(
        "--capture",
        type=str,
        help="Capture a baseline for this file.",
    )
    parser.add_argument(
        "--compare",
        type=str,
        help="Compare this file against its stored baseline.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List stored baselines.",
    )
    parser.add_argument(
        "--sample",
        type=str,
        default="baseline.py",
        help="Sample baseline file used by the built-in demo.",
    )
    parser.add_argument(
        "--changed",
        type=str,
        default="changed.py",
        help="Sample changed file used by the built-in demo.",
    )
    parser.add_argument(
        "--note",
        type=str,
        default=None,
        help="Optional note attached to a captured baseline.",
    )
    args = parser.parse_args()

    if args.list:
        cmd_list()
        return

    if args.capture:
        captured = Path(args.capture).expanduser()
        cmd_capture(captured, args.note)
        if args.compare:
            # Compare the second file against the baseline just captured.
            cmd_compare(Path(args.compare).expanduser(), compare_as=captured)
        return

    if args.compare:
        cmd_compare(Path(args.compare).expanduser())
        return

    # Built-in demo: capture a baseline for one file path, then simulate a
    # code change on that same logical path and compare against the baseline.
    baseline_path = resolve_sample(args.sample)
    changed_path = resolve_sample(args.changed)

    print("OASIS CI regression MVP demo")
    print("=" * 70)
    print(f"Baseline path   : {baseline_path}")
    print(f"Changed path    : {changed_path}")

    cmd_capture(baseline_path, "CI MVP demo baseline")
    cmd_compare(changed_path, compare_as=baseline_path)


if __name__ == "__main__":
    main()
