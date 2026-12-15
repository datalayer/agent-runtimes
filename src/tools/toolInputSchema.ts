/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The JSON Schema of a frontend tool's input, for every caller that needs
 * it as one: the browser harness (the AI SDK), and WebMCP (a browser's
 * agent). Nothing here imports a harness.
 *
 * @module tools/toolInputSchema
 */

import type { FrontendToolDefinition, ToolParameter } from '../types/tools';

/** JSON Schema for a tool that takes nothing. */
const NO_PARAMETERS = { type: 'object', properties: {} } as const;

/** The JSON Schema type for one of the shorthand parameter types. */
function schemaForParameter(parameter: ToolParameter): Record<string, unknown> {
  const described = parameter.description
    ? { description: parameter.description }
    : {};
  const enumerated = parameter.enum ? { enum: parameter.enum } : {};
  const base = { ...described, ...enumerated };

  switch (parameter.type) {
    case 'string[]':
      return { ...base, type: 'array', items: { type: 'string' } };
    case 'number[]':
      return { ...base, type: 'array', items: { type: 'number' } };
    case 'object[]':
      return {
        ...base,
        type: 'array',
        items: objectSchema(parameter.attributes),
      };
    case 'object':
      return { ...base, ...objectSchema(parameter.attributes) };
    default:
      return { ...base, type: parameter.type ?? 'string' };
  }
}

/** An object schema built from a nested attribute list. */
function objectSchema(
  attributes: ToolParameter[] | undefined,
): Record<string, unknown> {
  if (!attributes?.length) {
    return { type: 'object', properties: {} };
  }
  return { type: 'object', ...parametersToSchema(attributes) };
}

/** The `properties`/`required` pair for a list of parameters. */
function parametersToSchema(parameters: ToolParameter[]): {
  properties: Record<string, unknown>;
  required?: string[];
} {
  const properties: Record<string, unknown> = {};
  const required: string[] = [];
  for (const parameter of parameters) {
    properties[parameter.name] = schemaForParameter(parameter);
    if (parameter.required) {
      required.push(parameter.name);
    }
  }
  return required.length ? { properties, required } : { properties };
}

/**
 * The JSON Schema for a tool's input.
 *
 * `parameters` comes in two shapes, because two ecosystems put it there: the
 * notebook and document tools carry JSON Schema already, and CopilotKit-style
 * definitions carry a `ToolParameter[]`. The AG-UI path sends whichever it
 * finds straight over the wire; this does the same conversion so a tool
 * describes itself identically to a model in either harness.
 */
export function toolInputSchema(
  definition: Pick<FrontendToolDefinition, 'parameters'>,
): Record<string, unknown> {
  const parameters = definition.parameters;
  if (!parameters) {
    return { ...NO_PARAMETERS };
  }
  if (Array.isArray(parameters)) {
    return { type: 'object', ...parametersToSchema(parameters) };
  }
  // Already JSON Schema. Passed through rather than rebuilt: it is the tool
  // author's own description of the tool, and rewriting it could only lose
  // something the model was meant to see.
  return parameters as Record<string, unknown>;
}
