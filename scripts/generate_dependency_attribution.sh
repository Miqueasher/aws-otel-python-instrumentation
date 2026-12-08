#!/bin/bash
# Copyright Amazon.com, Inc. or its affiliates. All Rights Reserved.
# SPDX-License-Identifier: Apache-2.0
# Regenerate attribution/DEPENDENCY_ATTRIBUTION and attribution/DEPENDENCY_ATTRIBUTION_LAMBDA: the third-party code
# bundled in the Docker image and in the Lambda layer.
# Needs docker and jq; everything else runs in the images the Dockerfile builds with. See attribution/README.md.
set -euo pipefail

SCRIPT_DIR="$( cd "$( dirname "${BASH_SOURCE[0]}" )" && pwd )"
REPO_ROOT="$( cd "$SCRIPT_DIR/.." && pwd )"
WORK_DIR="$REPO_ROOT/.temp_attribution"
IMAGE_TAG=adot-python-attribution-build
LAMBDA_IMAGE_TAG=adot-python-attribution-lambda-build

cleanup() {
    echo "Cleaning up..."
    rm -rf "$WORK_DIR"
    docker rmi -f "$IMAGE_TAG" "$LAMBDA_IMAGE_TAG" > /dev/null 2>&1 || true
}

trap cleanup EXIT
rm -rf "$WORK_DIR" && mkdir -p "$WORK_DIR"

# Python dependencies: scan exactly what the Docker image installs (its "build" stage, after the gRPC removal),
# rather than a local install, which would differ in Python version and removed packages.
echo "Building the Docker image's install stage..."
docker build --quiet --target build -t "$IMAGE_TAG" "$REPO_ROOT" > /dev/null

echo "Generating dependency attribution..."
TEMP_PYTHON="$WORK_DIR/python.json"
TEMP_LAMBDA="$WORK_DIR/lambda.json"
TEMP_RUST="$WORK_DIR/rust.json"
docker run --rm -v "$REPO_ROOT:/repo:ro" "$IMAGE_TAG" \
    /repo/scripts/attribution/python_attribution.sh /operator-build/workspace > "$TEMP_PYTHON"

# Lambda layer: its own install (Python 3.14, with its removals), built from the context build-lambda-layer.sh uses.
echo "Building the Lambda layer's install stage..."
LAMBDA_CONTEXT="$WORK_DIR/lambda-context"
mkdir -p "$LAMBDA_CONTEXT"
tar -C "$REPO_ROOT/lambda-layer/src" --exclude=./build --exclude=./.tox --exclude=__pycache__ -cf - . \
    | tar -C "$LAMBDA_CONTEXT" -xf -
cp -R "$REPO_ROOT/aws-opentelemetry-distro" "$REPO_ROOT/attribution" "$LAMBDA_CONTEXT/"
# The layer's Dockerfile ships this file; a first run has none yet.
LAMBDA_FILE="$LAMBDA_CONTEXT/attribution/DEPENDENCY_ATTRIBUTION_LAMBDA"
[ -f "$LAMBDA_FILE" ] || echo '[]' > "$LAMBDA_FILE"
# The layer installs its packages in its Dockerfile's first stage (python314 today).
LAMBDA_STAGE=$(awk '$1 == "FROM" && $3 == "AS" { print $4; exit }' "$REPO_ROOT/lambda-layer/src/Dockerfile")
docker build --quiet --target "$LAMBDA_STAGE" -t "$LAMBDA_IMAGE_TAG" "$LAMBDA_CONTEXT" > /dev/null
docker run --rm -v "$REPO_ROOT:/repo:ro" "$LAMBDA_IMAGE_TAG" \
    /repo/scripts/attribution/python_attribution.sh /build/python > "$TEMP_LAMBDA"

# Generate Rust attribution for cp-utility (/bin/cp in the image), in the Rust image the Dockerfile builds it with.
echo "Generating Rust dependency attribution for cp-utility..."
RUST_IMAGE=$(awk '$1 == "FROM" && $3 == "AS" && $4 == "builder" { print $2 }' "$REPO_ROOT/Dockerfile")
docker run --rm -v "$REPO_ROOT:/repo:ro" "$RUST_IMAGE" \
    /repo/scripts/attribution/rust_attribution.sh /repo/tools/cp-utility > "$TEMP_RUST"

# Docker image: Python and Rust dependencies. Lambda layer: Python only; it has no /bin/cp.
jq -s 'add | sort_by(.Name)' "$TEMP_PYTHON" "$TEMP_RUST" > "$WORK_DIR/image.json"
jq 'sort_by(.Name)' "$TEMP_LAMBDA" > "$WORK_DIR/layer.json"

# finish <scan.json> <output file>
finish() {
TEMP_FILE=$1
OUTPUT_FILE=$2

if [ -f "$OUTPUT_FILE" ]; then
    echo "Merging with existing attribution..."
    # Merge: Index by Name@Version, preserve License/NoticeText/LicenseText from old file when new value is UNKNOWN,
    # allowing manual replacement if pip-license cannot find data.
    # Version changes trigger full refresh. Removes stale entries.
    jq -s -f "$SCRIPT_DIR/attribution/merge.jq" "$OUTPUT_FILE" "$TEMP_FILE" > "${TEMP_FILE}.merged"
    mv "${TEMP_FILE}.merged" "$TEMP_FILE"
fi

echo "Applying Apache-2.0 license text where applicable..."
# Sometimes pip-license struggles to find license text specifically for Apache-2.0/Apache Software License, give it
# a hand when this happens.
# The repository's own LICENSE is the Apache-2.0 text, so no download is needed.
jq --sort-keys --rawfile apacheLicense "$REPO_ROOT/LICENSE" '
    map(
        if ((.License == "Apache-2.0" or .License == "Apache Software License") and (.LicenseText == "UNKNOWN" or .LicenseText == null or .LicenseText == "")) then
            .LicenseText = $apacheLicense
        else
            .
        end
    )
' "$TEMP_FILE" > "${TEMP_FILE}.final"
mv "${TEMP_FILE}.final" "$OUTPUT_FILE"

echo "Dependency attribution generated at: $OUTPUT_FILE ($(jq length "$OUTPUT_FILE") entries)"
}
finish "$WORK_DIR/image.json" "$REPO_ROOT/attribution/DEPENDENCY_ATTRIBUTION"
finish "$WORK_DIR/layer.json" "$REPO_ROOT/attribution/DEPENDENCY_ATTRIBUTION_LAMBDA"
