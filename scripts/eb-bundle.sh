#!/usr/bin/env bash
# Make the Elastic Beanstalk source bundle: the Dockerfile and what it copies.
# Beanstalk's Docker platform builds the image from it on the instance.
#   bash scripts/eb-bundle.sh bundle.zip
# Only committed files go in (git archive), so no .venv, database or secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
git archive --format=zip -o "${1:?output zip}" HEAD Dockerfile .dockerignore API Assistant/finnova_assistant ':!API/screenshots'
echo "bundle: $1 ($(du -h "$1" | cut -f1))"
