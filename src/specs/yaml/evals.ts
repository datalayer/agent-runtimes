/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The evals of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  'confusion-matrix-evaluator':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: confusion-matrix-evaluator\nversion: 0.0.1\nname: Confusion Matrix Evaluator\ndescription: Aggregate evaluator for precision/recall style confusion-matrix reporting.\ncategory: Report\nevaluator_type: report\nexecutable: false\npydantic_class: ConfusionMatrixEvaluator\noutput_kind: report_table\ncost_tier: free\nlatency: fast\nrequires:\n  - expected_output\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  contains:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: contains\nversion: 0.0.1\nname: Contains\ndescription: Assert that expected content appears in the model output.\ncategory: Comparison\nevaluator_type: case\nexecutable: true\npydantic_class: ContainsEvaluator\noutput_kind: boolean\ncost_tier: free\nlatency: instant\nrequires:\n  - expected_output\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  'equals-expected':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: equals-expected\nversion: 0.0.1\nname: Equals Expected\ndescription: Compare model output against an expected value with strict matching.\ncategory: Comparison\nevaluator_type: case\nexecutable: true\npydantic_class: EqualsExpectedEvaluator\noutput_kind: boolean\ncost_tier: free\nlatency: instant\nrequires:\n  - expected_output\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  equals:
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: equals\nversion: 0.0.1\nname: Equals\ndescription: Assert exact equality between expected and actual values.\ncategory: Comparison\nevaluator_type: case\nexecutable: true\npydantic_class: EqualsEvaluator\noutput_kind: boolean\ncost_tier: free\nlatency: instant\nrequires:\n  - expected_output\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  'has-matching-span':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: has-matching-span\nversion: 0.0.1\nname: Has Matching Span\ndescription: Validate expected spans in structured traces and tool-call transcripts.\ncategory: Span-Based\nevaluator_type: case\nexecutable: false\npydantic_class: HasMatchingSpanEvaluator\noutput_kind: boolean\ncost_tier: free\nlatency: fast\nrequires:\n  - trace\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  'is-instance':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: is-instance\nversion: 0.0.1\nname: Is Instance\ndescription: Validate output type against an expected Python/JSON schema type.\ncategory: Type Validation\nevaluator_type: case\nexecutable: false\npydantic_class: IsInstanceEvaluator\noutput_kind: boolean\ncost_tier: free\nlatency: instant\nrequires:\n  - expected_type\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
  'llm-judge':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: llm-judge\nversion: 0.0.1\nname: LLM Judge\ndescription: Use an LLM-as-a-judge prompt to score quality and provide rationale.\ncategory: LLM-as-a-Judge\nevaluator_type: case\nexecutable: true\npydantic_class: LLMJudgeEvaluator\noutput_kind: score_and_assertion\ncost_tier: llm\nlatency: slow\nrequires:\n  - model\nsource: https://ai.pydantic.dev/evals/\ndefault_config:\n  threshold: 0.7\n',
  'max-duration':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: max-duration\nversion: 0.0.1\nname: Max Duration\ndescription: Assert response latency remains below a configured duration threshold.\ncategory: Performance\nevaluator_type: case\nexecutable: false\npydantic_class: MaxDurationEvaluator\noutput_kind: boolean_with_reason\ncost_tier: free\nlatency: instant\nrequires:\n  - duration_ms\nsource: https://ai.pydantic.dev/evals/\ndefault_config:\n  max_duration_ms: 5000\n',
  'precision-recall-evaluator':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\nid: precision-recall-evaluator\nversion: 0.0.1\nname: Precision Recall Evaluator\ndescription: Aggregate evaluator for precision, recall, and pass-rate style benchmark reporting.\ncategory: Report\nevaluator_type: report\nexecutable: false\npydantic_class: PrecisionRecallEvaluator\noutput_kind: report_curve\ncost_tier: free\nlatency: fast\nrequires:\n  - expected_output\nsource: https://ai.pydantic.dev/evals/\ndefault_config: {}\n',
};

export default SPECS;
