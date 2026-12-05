#!/usr/bin/env python3
"""Fix Hermes probe_api_models for endpoints that return a bare JSON array.

Together's /v1/models returns [...]; Hermes v0.22.5 (and upstream main as of
2026-12-05) assumes {"data": [...]} and raises AttributeError, which the
picker swallows silently — so the model picker shows only the currently
selected model instead of the live catalog.

Usage: python3 fix-together-models-probe.py /opt/hermes/hermes_cli/models.py
Exits non-zero if the target block is not found, so an upstream fix or
version bump fails the Docker build loudly instead of silently regressing.
"""
import sys

OLD = '''        probed = []
        for item in data.get("data", []):
            if isinstance(item, dict) and note_catalog_item(item):
                continue
            probed.append(item.get("id", ""))'''

NEW = '''        probed = []
        # Some OpenAI-compatible endpoints (e.g. Together) return a bare JSON
        # array instead of the {"data": [...]} envelope - handle both shapes.
        if isinstance(data, list):
            response_items = data
        elif isinstance(data, dict):
            response_items = data.get("data", [])
        else:
            response_items = []
        for item in response_items:
            if isinstance(item, dict) and note_catalog_item(item):
                continue
            probed.append(item.get("id", "") if isinstance(item, dict) else str(item))'''


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: fix-together-models-probe.py <models.py>", file=sys.stderr)
        return 2
    path = sys.argv[1]
    with open(path, encoding="utf-8") as f:
        src = f.read()
    count = src.count(OLD)
    if count == 0:
        if "response_items = data if isinstance(data, list)" in src or NEW in src:
            print(f"{path}: already patched, nothing to do")
            return 0
        print(
            f"{path}: target block not found - Hermes may have changed. "
            "Re-check probe_api_models before shipping this version.",
            file=sys.stderr,
        )
        return 1
    if count > 1:
        print(f"{path}: target block found {count} times, refusing to patch", file=sys.stderr)
        return 1
    with open(path, "w", encoding="utf-8") as f:
        f.write(src.replace(OLD, NEW))
    print(f"{path}: patched probe_api_models to handle bare-array /v1/models responses")
    return 0


if __name__ == "__main__":
    sys.exit(main())
