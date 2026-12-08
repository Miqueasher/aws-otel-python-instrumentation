#!/bin/bash
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
set -e

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
REPO_ROOT="$( cd "$SCRIPT_DIR/.." && pwd )"
# One file per artifact; shown in messages relative to the repository root, the same on every machine.
ATTRIBUTION_NAMES="attribution/DEPENDENCY_ATTRIBUTION attribution/DEPENDENCY_ATTRIBUTION_LAMBDA"

usage() {
    echo "Usage: $0 <license-config.yml>"
    echo "Example: $0 .github/allowed-licenses.yml"
    exit 1
}

if [ $# -ne 1 ]; then
    usage
fi

CONFIG_FILE="$1"

if [ ! -f "$CONFIG_FILE" ]; then
    echo "Error: Config file not found: $CONFIG_FILE"
    exit 1
fi

failed=0
for name in $ATTRIBUTION_NAMES; do
    if [ ! -f "$REPO_ROOT/$name" ]; then
        echo "Error: Attribution file not found: $name"
        exit 1
    fi

    echo "Validating dependency licenses in $name..."

    # Checks every license string, including SPDX expressions such as "MIT OR Apache-2.0", against the allow list.
    python3 "$SCRIPT_DIR/attribution/check_licenses.py" "$CONFIG_FILE" "$REPO_ROOT/$name" || failed=1
done

if [ "$failed" -eq 0 ]; then
    echo "✅ All dependency licenses are valid and allowed"
    exit 0
else
    echo "See 'If the check fails' in attribution/README.md for what to do."
    exit 1
fi
