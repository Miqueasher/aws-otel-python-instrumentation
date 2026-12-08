# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
"""License checks behind validate_dependency_attribution.sh. Stdlib only.

Usage: python3 check_licenses.py [--warn-unknown] <allow-licenses config.yml> <DEPENDENCY_ATTRIBUTION>
Prints the findings; exits 1 if any dependency has an unknown or disallowed license. With --warn-unknown, unknown
licenses are warnings and don't change the exit code.
"""

import json
import re
import sys
from pathlib import Path

# Weak copyleft: allowed for unmodified redistribution, but the source must be made available.
SOURCE_AVAILABILITY = re.compile(
    r"(MPL|EPL|CDDL|LGPL)[- ]|(Mozilla|Eclipse|Lesser General) Public License", re.IGNORECASE
)


def load_allowed(config_path):
    """The `allow-licenses:` and `baseline-licenses:` lists of a dependency-review-config style file."""
    return load_allowed_text(Path(config_path).read_text(encoding="utf-8"))


def load_allowed_text(text):
    allowed, in_list = [], False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped in ("allow-licenses:", "baseline-licenses:"):
            in_list = True
        elif in_list and stripped.startswith("- "):
            allowed.append(stripped[2:].strip().strip("'\""))
        elif in_list and stripped and not stripped.startswith("#"):
            in_list = False
    return allowed


def split_top_level(expr, operator):
    """Split expr on " AND " or " OR " where it isn't inside parentheses."""
    parts, depth, start, separator = [], 0, 0, f" {operator} "
    for i, char in enumerate(expr):
        depth += {"(": 1, ")": -1}.get(char, 0)
        if depth == 0 and expr.startswith(separator, i):
            parts.append(expr[start:i])
            start = i + len(separator)
    return parts + [expr[start:]]


def satisfies(expr, allowed):
    """Whether an SPDX expression is allowed: one side of an OR is enough, every part of an AND must be allowed, and
    AND binds tighter than OR. "X WITH exception" must be on the list as written. `allowed` is lowercased."""
    expr = expr.strip()
    if expr.lower() in allowed:
        return True
    for operator, combine in (("OR", any), ("AND", all)):
        parts = split_top_level(expr, operator)
        if len(parts) > 1:
            return combine(satisfies(part, allowed) for part in parts)
    if expr.startswith("(") and expr.endswith(")"):
        return satisfies(expr[1:-1], allowed)
    return False


def is_allowed(license_string, allowed):
    """An allowlist entry (including pip's free-text names such as "MIT License") or an SPDX expression the list
    satisfies. pip joins several classifiers with ";", and every part must be allowed. Cargo's legacy "MIT/Apache-2.0"
    means "MIT OR Apache-2.0". A blank string is never allowed."""
    allowed = {a.lower() for a in allowed}

    def one(part):
        if "/" in part and " " not in part:
            part = part.replace("/", " OR ")
        return satisfies(part, allowed)

    parts = [p.strip() for p in license_string.split(";") if p.strip()]
    return license_string.strip().lower() in allowed or (bool(parts) and all(one(p) for p in parts))


def describe(d):
    return f"{d['Name']} {d['Version']} {d['License']} {d.get('URL', '')}"


def main(config_path, attribution_path, warn_unknown=False):
    allowed = load_allowed(config_path)
    deps = sorted(json.loads(Path(attribution_path).read_text(encoding="utf-8")), key=lambda d: d["Name"].lower())
    # Maven BOMs only pin versions and contain no code. Logged so that a real package with such a name is noticed.
    boms = [d for d in deps if d["Name"].endswith(("-bom", "-bom-alpha"))]
    for d in boms:
        print(f"skipped (BOM, no code): {d['Name']} {d['Version']}")
    deps = [d for d in deps if d not in boms]
    if not deps:
        print(f"::error::no dependencies found: {attribution_path}")
        return 1
    # A package can be listed once per license it is offered under; it passes if any of them is allowed.
    passing = {(d["Name"], d["Version"]) for d in deps if is_allowed(d["License"], allowed)}
    unknown = [d for d in deps if d["License"] == "UNKNOWN" or d["LicenseText"] == "UNKNOWN"]
    disallowed = [d for d in deps if d["License"] != "UNKNOWN" and (d["Name"], d["Version"]) not in passing]
    source = [d for d in deps if d not in disallowed and SOURCE_AVAILABILITY.search(d["License"])]

    level = "warning" if warn_unknown else "error"
    for d in unknown:
        print(f"::{level}::unknown license or license text: {describe(d)}")
    for d in disallowed:
        print(f"::error::license needs approval: {describe(d)}")
    if source:
        print("ℹ️  Weak copyleft: allowed unmodified, but recipients must be able to get the source")
        print("   (see 'Weak copyleft' in attribution/README.md):\n")
        for d in source:
            print(f"  • {d['Name']} ({d['Version']}): {d['License']}")
        print()
    return 1 if (unknown and not warn_unknown) or disallowed else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--warn-unknown"]
    sys.exit(main(*args, warn_unknown="--warn-unknown" in sys.argv[1:]))
