/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The kinds whose specs can be downloaded as YAML: the catalogue's folders. */
export const SPEC_YAML_KINDS: readonly string[] = [
  'agents',
  'backend-tools',
  'battles',
  'benchmarks',
  'decisions',
  'env-vars',
  'evals',
  'events',
  'flows',
  'fragments',
  'frames',
  'frontend-tools',
  'gates',
  'guards',
  'harnesses',
  'identities',
  'mcp-servers',
  'memory',
  'model-providers',
  'models',
  'notifications',
  'ops',
  'outputs',
  'policies',
  'protocol-tools',
  'protocols',
  'runtime-engines',
  'scenes',
  'sessions',
  'skills',
  'speech-models',
  'stages',
  'standards',
  'strategies',
  'teams',
  'tracks',
  'triggers',
  'ui',
  'ui-renderers',
  'voices',
];

async function specsOf(
  kind: string,
): Promise<Record<string, string> | undefined> {
  switch (kind) {
    case 'agents':
      return (await import('./agents')).default;
    case 'backend-tools':
      return (await import('./backendTools')).default;
    case 'battles':
      return (await import('./battles')).default;
    case 'benchmarks':
      return (await import('./benchmarks')).default;
    case 'decisions':
      return (await import('./decisions')).default;
    case 'env-vars':
      return (await import('./envVars')).default;
    case 'evals':
      return (await import('./evals')).default;
    case 'events':
      return (await import('./events')).default;
    case 'flows':
      return (await import('./flows')).default;
    case 'fragments':
      return (await import('./fragments')).default;
    case 'frames':
      return (await import('./frames')).default;
    case 'frontend-tools':
      return (await import('./frontendTools')).default;
    case 'gates':
      return (await import('./gates')).default;
    case 'guards':
      return (await import('./guards')).default;
    case 'harnesses':
      return (await import('./harnesses')).default;
    case 'identities':
      return (await import('./identities')).default;
    case 'mcp-servers':
      return (await import('./mcpServers')).default;
    case 'memory':
      return (await import('./memory')).default;
    case 'model-providers':
      return (await import('./modelProviders')).default;
    case 'models':
      return (await import('./models')).default;
    case 'notifications':
      return (await import('./notifications')).default;
    case 'ops':
      return (await import('./ops')).default;
    case 'outputs':
      return (await import('./outputs')).default;
    case 'policies':
      return (await import('./policies')).default;
    case 'protocol-tools':
      return (await import('./protocolTools')).default;
    case 'protocols':
      return (await import('./protocols')).default;
    case 'runtime-engines':
      return (await import('./runtimeEngines')).default;
    case 'scenes':
      return (await import('./scenes')).default;
    case 'sessions':
      return (await import('./sessions')).default;
    case 'skills':
      return (await import('./skills')).default;
    case 'speech-models':
      return (await import('./speechModels')).default;
    case 'stages':
      return (await import('./stages')).default;
    case 'standards':
      return (await import('./standards')).default;
    case 'strategies':
      return (await import('./strategies')).default;
    case 'teams':
      return (await import('./teams')).default;
    case 'tracks':
      return (await import('./tracks')).default;
    case 'triggers':
      return (await import('./triggers')).default;
    case 'ui':
      return (await import('./ui')).default;
    case 'ui-renderers':
      return (await import('./uiRenderers')).default;
    case 'voices':
      return (await import('./voices')).default;
    default:
      return undefined;
  }
}

/**
 * The raw YAML of one spec of the catalogue, by its kind (the catalogue's
 * folder, e.g. `agents`, `protocols`, `mcp-servers`) and its id; undefined
 * when the catalogue has no such spec. Only that kind's module is loaded.
 */
export async function loadSpecYaml(
  kind: string,
  id: string,
): Promise<string | undefined> {
  return (await specsOf(kind))?.[id];
}
