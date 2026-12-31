#!/usr/bin/env bash
# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

# One part of the suite, run by several pytest processes at once:
# `pytest-parts.sh <part> <parts> <processes> [pytest arguments]`.
#
# The part's test modules (pytest-shard.sh) are dealt to the processes in
# turn, so every module is run by one process and one only, the same one from
# run to run, and each process runs its modules in their order. A process
# collects its own modules and no others: workers that each collect the whole
# part spent more time collecting than a part takes to run.
#
# Each process keeps its coverage in a file of its own
# (.coverage.part<part>.<process>) and its output in a log, printed when all
# have ended. The exit status is 1 when any process failed.
set -uo pipefail

part="$1"
parts="$2"
processes="$3"
shift 3

mapfile -t modules < <("$(dirname "$0")/pytest-shard.sh" "$part" "$parts")
if ((${#modules[@]} == 0)); then
  echo "pytest-parts.sh: part $part of $parts holds no test module" >&2
  exit 2
fi

pids=()
for process in $(seq 1 "$processes"); do
  dealt=()
  for index in "${!modules[@]}"; do
    if ((index % processes == process - 1)); then
      dealt+=("${modules[$index]}")
    fi
  done
  COVERAGE_FILE=".coverage.part${part}.${process}" \
    pytest "${dealt[@]}" "$@" >"pytest-part${part}-${process}.log" 2>&1 &
  pids+=($!)
done

status=0
failed=()
for process in $(seq 1 "$processes"); do
  if ! wait "${pids[$((process - 1))]}"; then
    status=1
    failed+=("$process")
  fi
done
for process in $(seq 1 "$processes"); do
  echo "::group::Process ${process} of ${processes}"
  cat "pytest-part${part}-${process}.log"
  echo "::endgroup::"
done
# What each process ended with, and every test that failed, outside the groups.
for process in $(seq 1 "$processes"); do
  grep -E '^(FAILED|ERROR) ' "pytest-part${part}-${process}.log" || true
  echo "Process ${process}: $(grep -E '^=+ .* in [0-9.]+s' "pytest-part${part}-${process}.log" | tail -n 1)"
done
if ((status != 0)); then
  echo "Failed: process ${failed[*]} of part ${part}" >&2
fi
exit "$status"
