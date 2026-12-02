/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an example brings with it, read from its id.
 *
 * Any example may be given a cloud runtime; whether it renders a surface on
 * that runtime is the example's business. An agent needs a runtime to run
 * *on*, not a notebook to run *against*: `AgentToolApprovalsExample` renders
 * no code surface at all and still wants an agent in the cloud.
 *
 * @module examples/utils/exampleSurfaces
 */

/**
 * Whether this example is a sandbox and nothing else.
 *
 * An example with `Agent` in its name creates an agent of its own and so has an
 * agent base URL worth recording in the summary; one without is a bare surface.
 * A different question from where it can run, and the only one a name can
 * actually answer.
 */
export function isSandboxOnlyExample(exampleId: string): boolean {
  return (
    (exampleId.includes('Notebook') || exampleId.includes('Cell')) &&
    !exampleId.includes('Agent')
  );
}
