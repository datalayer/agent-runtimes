#!/usr/bin/env bash
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# The test modules of one part of the suite: `pytest-shard.sh <part> <parts>`
# prints every `<parts>`-th module of agent_runtimes/tests, sorted by path,
# starting at the `<part>`-th. Every module is in one part and one only, and
# the same one from run to run.
set -euo pipefail

part="$1"
parts="$2"
if ! [[ "$part" =~ ^[0-9]+$ && "$parts" =~ ^[0-9]+$ ]] || ((part < 1 || part > parts)); then
  echo "pytest-shard.sh: part $part of $parts is none" >&2
  exit 2
fi
find agent_runtimes/tests -name 'test_*.py' | LC_ALL=C sort | awk -v part="$part" -v parts="$parts" 'NR % parts == part % parts'
