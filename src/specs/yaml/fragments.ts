/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The fragments of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  'notebook-surfaces':
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Capability fragment: the surfaces an agent drives.\n#\n# Not a runnable agent — no model, no system prompt — which is the point. The\n# notebook specialists include this rather than inheriting from the base agent,\n# because inheriting would also inherit the base's subagent list and let\n# @NotebookCompactor delegate to itself.\n\nid: notebook-surfaces\nversion: 0.0.1\n\nfrontend_tools:\n  - jupyter-notebook:0.0.1\n\ntags:\n  - notebook\n",
};

export default SPECS;
