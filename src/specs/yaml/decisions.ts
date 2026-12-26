/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The decisions of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  jev: '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Decisions Specification: Jev\n# How an agent decides: typed questions about a text — yes or no, a choice\n# among options, a score on a scale — asked of Jev, the typed-decision model\n# at Cloudflare Workers AI, through datalayer-ai-inference\'s `/decisions`.\n# An agent has the capability when its spec says `decisions: jev:0.0.1`; it\n# then gets the `decide` backend tool, asked of this spec\'s model.\n\nid: jev\nversion: 0.0.1\nname: Jev\ndescription: >-\n  Typed decisions about a text, asked of Jev at Cloudflare Workers AI: does a\n  statement hold (yes or no, with its probability), which of named options\n  fits, or where something sits on a scale — each answered with calibrated\n  probabilities and paid from the account\'s credits.\n\n# Whether an agent spec is offered these decisions today.\nenabled: true\n\n# The model the questions are asked of: a model of the catalogue that answers\n# typed decisions (its `capabilities` say `decisions`).\nmodel: "cloudflare:wrk/typesafe/jev"\n\n# The question types it answers: noul (does a statement hold), choice (one of\n# named options), score (a step of a rubric, lowest first).\nquestions:\n  - noul\n  - choice\n  - score\n\n# The limits of one call: how many questions, and how long the text they are\n# about may be, in characters.\nmax_questions: 10\nmax_text_length: 20000\n\ntags:\n  - decisions\n  - jev\n  - cloudflare\n\nicon: "@primer/octicons-react:law"\nemoji: "⚖️"\n',
};

export default SPECS;
