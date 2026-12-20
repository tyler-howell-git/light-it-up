#!/usr/bin/env bash
# Build dist/geeni-lights.tar.gz from the last commit, for copying to the Pi.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p dist
git archive --format=tar.gz --prefix=geeni-lights/ -o dist/geeni-lights.tar.gz HEAD
echo "Wrote dist/geeni-lights.tar.gz"
