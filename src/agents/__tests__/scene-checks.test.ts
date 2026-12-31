/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * What an editor refuses of a scene is what `agent` refuses:
 * every sentence of `sceneChecks` is agentspecs' own, in agentspecs'
 * order, each one at a time as agentspecs stops where it stops.
 *
 * The table is not written by hand. `scripts/record-scene-checks.py` runs
 * agentspecs itself (`parse_scene`, then `scene_problems`) over one scene per
 * sentence, and two that play, and writes down what it says; this file holds
 * the module to it. Two copies of a rule drift unless something compares
 * them. Each case is a scene as a person writes it, in agentspecs' spelling,
 * so the table also exercises the reader (`sceneOfYaml`).
 *
 * What is the landing Studio's own — that its words are a Maker's, and that
 * both of its surfaces read this module — is tested there.
 */

import { readFileSync } from 'fs';
import { join } from 'path';
import { describe, expect, it } from 'vitest';
import {
  AGENTSPECS_OWN,
  SECTION_WORDS,
  STAGE_SECTIONS,
  entryOf,
  problemsOfSections,
  sceneCheck,
  sceneProblems,
  sceneShapeProblem,
  sectionOfKey,
  transcriptLineOf,
} from '../agents/sceneChecks';
import {
  TEXT_KEYS,
  sceneAsWritten,
  sceneOfData,
  sceneOfYaml,
  sceneTextProblems,
  sceneWithDerived,
  sceneYamlOf,
} from '../agents/sceneYaml';
import { SCENE_CATALOGUE } from '../../specs/scenes';

type Case = { name: string; yaml: string; says: string[] };
const table = JSON.parse(
  readFileSync(join(__dirname, 'fixtures', 'sceneCheckCases.json'), 'utf8'),
) as {
  recordedWith: string;
  cases: Case[];
};
const named = (name: string): Case => {
  const one = table.cases.find(each => each.name === name);
  if (!one) {
    throw new Error(`no case named ${name}`);
  }
  return one;
};

const specOf = (yaml: string) => {
  const read = sceneOfYaml(yaml);
  if (!read.spec) {
    throw new Error(`the case does not read as a scene: ${read.problem}`);
  }
  return read.spec;
};

describe('what an editor refuses of a scene is what `agent` refuses', () => {
  it('has a case for every sentence agentspecs says, recorded from agentspecs itself', () => {
    expect(table.recordedWith).toBe('scripts/record-scene-checks.py');
    expect(table.cases.length).toBeGreaterThanOrEqual(34);
    // Two of them play: a scene with nothing wrong, and a system reached through a connection.
    // Three play: a scene with nothing wrong, a system reached through a
    // connection, and a scene of a team whose cast says personas and briefs.
    expect(table.cases.filter(one => one.says.length === 0)).toHaveLength(3);
  });

  // As a person meets it: the text in, agentspecs' sentences out — its shape
  // refused before it is read into a spec, as pydantic refuses it, and the
  // rules read on what it says once its shape is right.
  const says = (yaml: string): string[] =>
    sceneTextProblems(yaml).map(problem => problem.says);

  for (const one of table.cases) {
    it(`says the same of ${one.name}`, () => {
      expect(says(one.yaml)).toEqual(one.says);
    });
  }

  it('says nothing twice: every case is one sentence at a time, as agentspecs stops where it stops', () => {
    for (const one of table.cases) {
      const said = says(one.yaml);
      expect(new Set(said).size).toBe(said.length);
    }
  });

  it('reads the rules on the spec a text says, once its shape is right', () => {
    for (const one of table.cases) {
      const read = sceneOfYaml(one.yaml);
      if (read.spec) {
        // Read from a text, the spec is what was written.
        expect(
          sceneCheck(read.spec, undefined, { written: true }).map(
            problem => problem.says,
          ),
        ).toEqual(one.says);
      }
    }
    expect(sceneTextProblems('cast: [')[0].says).toMatch(
      /^The text does not read/,
    );
  });
});

describe('each refusal says which part of the scene it is about', () => {
  it('reads the stage’s own refusals apart: where each player runs, and what the audience may do', () => {
    const inTheBrowser = named('an address for a member in the browser');
    const visitors = named('visitors may watch and a member has no address');
    expect(
      problemsOfSections(
        sceneCheck(specOf(inTheBrowser.yaml)),
        STAGE_SECTIONS,
      ).map(problem => problem.says),
    ).toEqual(inTheBrowser.says);
    expect(
      problemsOfSections(sceneCheck(specOf(visitors.yaml)), STAGE_SECTIONS).map(
        problem => problem.says,
      ),
    ).toEqual(visitors.says);
    expect(sceneCheck(specOf(visitors.yaml))[0].section).toBe('audience');
    expect(sceneCheck(specOf(inTheBrowser.yaml))[0].section).toBe('stage');
  });

  it('puts a script’s refusal under what happens, and a setting’s under what is on stage', () => {
    const beat = named('a beat moved by someone not in the cast');
    const system = named('a system nobody reaches');
    expect(sceneCheck(specOf(beat.yaml))[0].section).toBe('script');
    expect(sceneCheck(specOf(system.yaml))[0].section).toBe('setting');
    expect(
      problemsOfSections(sceneCheck(specOf(beat.yaml)), STAGE_SECTIONS),
    ).toEqual([]);
  });

  it('names every section a person reads, the stage’s among them', () => {
    expect(Object.keys(SECTION_WORDS).sort()).toEqual([
      'audience',
      'cast',
      'rehearsal',
      'scene',
      'script',
      'setting',
      'stage',
    ]);
    expect(STAGE_SECTIONS).toEqual(['stage', 'audience']);
    for (const one of table.cases) {
      for (const problem of sceneTextProblems(one.yaml)) {
        expect(SECTION_WORDS[problem.section]).toBeTruthy();
      }
    }
  });

  it('files a refusal of the shape under the part whose key it names', () => {
    const section = (name: string) =>
      sceneTextProblems(named(name).yaml)[0].section;
    expect(section('a cast that is a word')).toBe('cast');
    expect(section('a member running nowhere')).toBe('cast');
    expect(section('an audience nobody can be')).toBe('audience');
    expect(section('a rehearsal bound that is no duration')).toBe('rehearsal');
    expect(section('places that are a word')).toBe('stage');
    expect(section('a name that is a number')).toBe('scene');
    // Both faults are said; the part is the first's.
    expect(section('two things wrong at once')).toBe('cast');
    expect(sectionOfKey('deployment')).toBe('stage');
    expect(sectionOfKey('nothing-of-the-kind')).toBe('scene');
  });

  it('never throws on a scene of the wrong shape: it refuses it', () => {
    // A cast written as one word does not make the reader throw.
    for (const yaml of [
      'schema: agent.scene/v1\nid: x\nname: X\ncast: sales\n',
      'schema: agent.scene/v1\nid: x\nname: X\nscript: 3\nstage: []\n',
    ]) {
      expect(() => sceneTextProblems(yaml)).not.toThrow();
      expect(sceneTextProblems(yaml).length).toBe(1);
    }
  });
});

describe('what stays agentspecs’', () => {
  it('names the checks the browser cannot make, so no second set of them is written', () => {
    // A tool a system does not offer is the browser's: the
    // catalogue says what each server offers and for what (\`SERVER_ACTIONS\`).
    expect(AGENTSPECS_OWN).toHaveLength(1);
    expect(AGENTSPECS_OWN.join(' ')).not.toMatch(
      /tool a system does not offer/,
    );
    // And a person's own agent since the same day: the Studio has them.
    expect(AGENTSPECS_OWN.join(' ')).not.toMatch(/kept in your space/);
    expect(AGENTSPECS_OWN.join(' ')).toMatch(/recording/);
    // And a cast under a team since the same day: the editor writes an inline
    // cast, so a team in its text is one a person wrote.
    expect(AGENTSPECS_OWN.join(' ')).not.toMatch(
      /names a team of the catalogue/,
    );
  });
});

describe('the pieces of the reading', () => {
  it('reads the entry agentspecs reads: the one said, else the initiator, else the first of the cast', () => {
    const spec = specOf(named('a scene that plays').yaml);
    expect(entryOf(spec)).toBe('sales');
    expect(entryOf({ ...spec, entry: '' })).toBe('sales');
    expect(
      entryOf({
        ...spec,
        entry: '',
        cast: spec.cast.map(member => ({ ...member, role: 'contributor' })),
      }),
    ).toBe('sales');
    expect(entryOf({ ...spec, entry: '', cast: [] })).toBe('');
  });

  it('reads a rehearsal’s line as the transcript writes it: an ask, a tool, an answer', () => {
    expect(transcriptLineOf('You → Sales')).toEqual({
      who: 'You',
      whom: 'Sales',
      detail: '',
    });
    expect(transcriptLineOf('Accounting → Odoo: odoo_accounting_*')).toEqual({
      who: 'Accounting',
      whom: 'Odoo',
      detail: 'odoo_accounting_*',
    });
    expect(transcriptLineOf('Accounting: a table')).toEqual({
      who: 'Accounting',
      whom: '',
      detail: 'a table',
    });
    expect(transcriptLineOf('nothing at all')).toBeUndefined();
  });

  it('refuses a member placed outside the box, as the spec does: fractions, not pixels', () => {
    const spec = specOf(named('a scene that plays').yaml);
    expect(sceneShapeProblem(spec)).toBeUndefined();
    const pixels = {
      ...spec,
      stage: { ...spec.stage, positions: { sales: { x: 40, y: 0.5 } } },
    };
    expect(sceneShapeProblem(pixels)?.says).toBe(
      'probe: stage.positions.sales.x: Input should be less than or equal to 1',
    );
    expect(sceneShapeProblem(pixels)?.section).toBe('stage');
    const under = {
      ...spec,
      stage: { ...spec.stage, positions: { sales: { x: 0.2, y: -1 } } },
    };
    expect(sceneShapeProblem(under)?.says).toBe(
      'probe: stage.positions.sales.y: Input should be greater than or equal to 0',
    );
  });

  it('writes back what it read: a scene that plays reads the same after a round trip', () => {
    const spec = specOf(named('a scene that plays').yaml);
    expect(specOf(sceneYamlOf(spec))).toEqual(spec);
  });

  it('spells every key the catalogue’s generator spells: none is written as the spec spells it', () => {
    const generator = readFileSync(
      join(
        __dirname,
        '..',
        '..',
        '..',
        'scripts',
        'codegen',
        'generate_scenes.py',
      ),
      'utf8',
    );
    const camel = /^CAMEL = \{\n([\s\S]*?)^\}/m.exec(generator)?.[1] ?? '';
    const spelled = Object.fromEntries(
      [...camel.matchAll(/"(\w+)": "(\w+)"/g)].map(([, text, spec]) => [
        text,
        spec,
      ]),
    );
    expect(Object.keys(spelled).length).toBeGreaterThan(0);
    expect(TEXT_KEYS).toEqual(spelled);
  });

  it('writes every scene of the catalogue as a scene file, and reads it back the same', () => {
    const scenes = Object.entries(SCENE_CATALOGUE);
    expect(scenes.length).toBeGreaterThan(0);
    // The catalogue fills a member's colour from its agent: some scene has one.
    expect(
      scenes.some(([, spec]) => spec.cast.some(one => one.persona.color)),
    ).toBe(true);
    for (const [id, spec] of scenes) {
      const written = sceneAsWritten(spec);
      // What is not written by hand is in no scene file: agentspecs refuses it.
      expect(Object.keys(written)).not.toContain('setup');
      expect(Object.keys(written)).not.toContain('played');
      expect(JSON.stringify(written.cast ?? [])).not.toContain('"color"');
      const read = sceneOfYaml(sceneYamlOf(spec));
      expect(read.problem, id).toBeUndefined();
      // The same scene: its cast, what happens in it and where it plays,
      // as a scene read from its item has them (`sceneOfData`).
      const whole0 = sceneOfData(spec);
      expect(read.spec!.name, id).toBe(spec.name);
      expect(
        read.spec!.cast.map(one => one.member),
        id,
      ).toEqual(spec.cast.map(one => one.member));
      expect(sceneAsWritten(read.spec!).script, id).toEqual(
        sceneAsWritten(whole0).script,
      );
      expect(sceneAsWritten(read.spec!).stage, id).toEqual(
        sceneAsWritten(whole0).stage,
      );
      // Written and read once more, it is written the same: a reading adds
      // what a scene leaves unsaid (its language) once, and nothing after.
      const again = sceneOfYaml(sceneYamlOf(read.spec!));
      expect(again.problem, id).toBeUndefined();
      expect(sceneAsWritten(again.spec!), id).toEqual(
        sceneAsWritten(read.spec!),
      );
      // And what is not written is carried back from the scene it was read from.
      const whole = sceneWithDerived(read.spec!, spec);
      expect(
        whole.cast.map(one => one.persona.color),
        id,
      ).toEqual(spec.cast.map(one => one.persona.color));
      expect(whole.setup, id).toEqual(spec.setup ?? []);
      expect(whole.played, id).toEqual(spec.played);
    }
  });

  it('carries a member’s colour back only while it is the same member of the same agent', () => {
    const [spec] = Object.values(SCENE_CATALOGUE).filter(one =>
      one.cast.some(member => member.persona.color),
    );
    const read = sceneOfYaml(sceneYamlOf(spec)).spec!;
    const index = spec.cast.findIndex(member => member.persona.color);
    expect(read.cast[index].persona.color).toBeUndefined();
    expect(sceneWithDerived(read, spec).cast[index].persona.color).toBe(
      spec.cast[index].persona.color,
    );
    const recast = {
      ...read,
      cast: read.cast.map((member, at) =>
        at === index ? { ...member, agent: 'another:1', ref: '' } : member,
      ),
    };
    expect(
      sceneWithDerived(recast, spec).cast[index].persona.color,
    ).toBeUndefined();
  });
});

describe("a scene of the person's own agents", () => {
  /*
   * agentspecs reads the catalogue only, so to `agent` a member that is one of
   * the person's own agents — written as its uid — reaches no system.
   * The Studio has the person's agents and judges them by what they
   * truly reach, in the same sentences.
   */
  const OWN = `schema: agent.scene/v1
id: probe
version: 0.0.1
name: Probe
entry: mine
cast:
  - member: mine
    agent: 01MYOWNAPPUID000000000000
    role: contributor
    runs_in: runtime
setting:
  systems:
    - server: odoo-accounting
      as: Odoo
script:
  - id: open
    cue:
      say: Show the books
    expect: It is answered
    moves:
      - who: mine
        asks: odoo-accounting
        over: mcp
        tool: odoo_accounting_list_invoices
`;
  const mine = (only?: string[]) => ({
    '01MYOWNAPPUID000000000000': {
      name: 'Mine',
      emoji: '\u{1F4D2}',
      mcpServers: [{ server: 'odoo-accounting', ...(only ? { only } : {}) }],
    },
  });
  const said = (own?: Parameters<typeof sceneTextProblems>[1]) =>
    sceneTextProblems(OWN, own).map(problem => problem.says);

  it('without them, says what `agent` says: the system is reached by no one', () => {
    expect(said()).toEqual([
      "The system 'Odoo' (odoo-accounting) is on stage, and no member of the cast reaches it.",
      "Beat 'open': 'mine' asks 'odoo-accounting' (odoo-accounting), which it reaches through no connection.",
    ]);
  });

  it('with them, reads what the agent really reaches: nothing stands in the way', () => {
    expect(said(mine())).toEqual([]);
  });

  it('refuses a tool its connections do not reach, naming it as the cast does', () => {
    // No persona name is said, so the member is read by its agent's name.
    expect(said(mine(['odoo_accounting_get_*']))).toEqual([
      "Beat 'open': 'mine' asks 'odoo-accounting' for 'odoo_accounting_list_invoices', a tool no connection of Mine offers.",
    ]);
  });

  it('never lets one of them stand in for an agent of the catalogue', () => {
    // The catalogue's answer wins: an own agent may not shadow `accounting`.
    const shadow = { accounting: { name: 'Shadow', mcpServers: [] } };
    const books = named('a system reached through a connection');
    expect(
      sceneTextProblems(books.yaml, shadow).map(problem => problem.says),
    ).toEqual(books.says);
  });
});

describe('a cast under a team, judged on what was written', () => {
  it('speaks of a team a person wrote, and never of a catalogue scene read resolved', () => {
    // Read from text: refused, as agentspecs refuses it.
    const wrote = named('a cast under a team says what a member is');
    expect(sceneTextProblems(wrote.yaml).map(problem => problem.says)).toEqual(
      wrote.says,
    );
    // The same spec handed over as a spec, as the catalogue's are: its cast
    // may be its team's filled in, so nothing is said of it.
    expect(sceneProblems(specOf(wrote.yaml))).toEqual([]);
  });
});
