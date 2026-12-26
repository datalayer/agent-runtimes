# Copyright (c) 2025-2026 Datalayer, Inc.
# Distributed under the terms of the Modified BSD License.

"""Remote evals package.

Provides the remote (platform) evalset/experiment/run helpers, evaluators,
report engine, and orchestration runner (:func:`execute_evalset_spec`) used by
the ``agent benchmarks`` CLI, the GitHub Action, and the examples.

"Remote" here means the run is orchestrated against the Datalayer platform
(evalset/experiment/run records are created via the evals API). The agent under
test can execute either on a cloud runtime (``execution_target="cloud"``) or on
a local ``agent-runtimes`` server (``execution_target="local"``); in both cases
the grading and persistence happen through the remote platform API.

For the purely in-process scorer (no platform records, no runtime launch) see
:class:`agent_runtimes.evals.local.EvalRunner`.
"""

from agent_runtimes.evals.remote.evals import (
    build_eval_report,
    load_evalset_spec,
    make_client,
    merge_dicts,
    now_iso,
    parse_json_file,
    parse_json_value,
    render_eval_report_markdown,
    timestamp_slug,
    watch_runs,
    write_eval_report_csv,
    write_eval_reports,
)
from agent_runtimes.evals.remote.evaluators import (
    MissingExpectationError,
    UnexecutableEvaluatorError,
    cases_missing_expectation,
    evaluate_evalset,
    evaluate_run,
    evaluator_lacks_expectation,
    missing_expectation_message,
    require_executable_evaluators,
    run_and_evaluate_evalset,
    run_case_evaluators,
    unexecutable_evaluators,
)
from agent_runtimes.evals.remote.runner import (
    benchmark_url,
    ensure_experiments,
    execute_evalset_spec,
    launch_config,
    launch_outcome_lines,
    launch_url,
    resolve_evalset,
    submit_launch,
    watch_launch,
)
from agent_runtimes.evals.report import (
    average_latest_pass_rate,
    collect_report_failures,
    iter_report_runs,
)

__all__ = [
    "MissingExpectationError",
    "UnexecutableEvaluatorError",
    "average_latest_pass_rate",
    "benchmark_url",
    "build_eval_report",
    "cases_missing_expectation",
    "collect_report_failures",
    "ensure_experiments",
    "evaluate_evalset",
    "evaluator_lacks_expectation",
    "evaluate_run",
    "execute_evalset_spec",
    "launch_config",
    "launch_outcome_lines",
    "launch_url",
    "iter_report_runs",
    "load_evalset_spec",
    "make_client",
    "merge_dicts",
    "missing_expectation_message",
    "now_iso",
    "parse_json_file",
    "parse_json_value",
    "render_eval_report_markdown",
    "require_executable_evaluators",
    "resolve_evalset",
    "run_and_evaluate_evalset",
    "run_case_evaluators",
    "submit_launch",
    "timestamp_slug",
    "unexecutable_evaluators",
    "watch_launch",
    "watch_runs",
    "write_eval_report_csv",
    "write_eval_reports",
]
