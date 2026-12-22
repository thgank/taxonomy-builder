#!/usr/bin/env bash
set -euo pipefail

CONFIG="${1:-research/configs/twenty_newsgroups.yaml}"
shift || true

python3 -m research.run_experiment --config "$CONFIG" "$@"
