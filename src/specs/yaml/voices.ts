/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/*
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

/** The voices of the catalogue, each id to the YAML of its file. */
const SPECS: Record<string, string> = {
  'kokoro-af-heart':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Voice: Heart, Kokoro, American English\n\nid: kokoro-af-heart\nversion: 0.0.1\nname: Heart\ndescription: A warm American English voice, Kokoro\'s best graded (A).\nengine: kokoro\nmodel: kokoro-82m\nvoice: af_heart\nlanguages: [en-US]\nwhere: [server, machine]\nlicence:\n  weights: Apache-2.0\nattribution: ""\nwatermark: false\nsample: Hello. I read the answers aloud, sentence by sentence, as they are written.\n',
  'kokoro-bf-emma':
    '# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Voice: Emma, Kokoro, British English\n\nid: kokoro-bf-emma\nversion: 0.0.1\nname: Emma\ndescription: A clear British English voice.\nengine: kokoro\nmodel: kokoro-82m\nvoice: bf_emma\nlanguages: [en-GB]\nwhere: [server, machine]\nlicence:\n  weights: Apache-2.0\nattribution: ""\nwatermark: false\nsample: Hello. I read the answers aloud, sentence by sentence, as they are written.\n',
  'kokoro-ff-siwis':
    "# Copyright (c) 2025-2026 Datalayer, Inc.\n# Distributed under the terms of the Modified BSD License.\n\n# Voice: Siwis, Kokoro, French\n\nid: kokoro-ff-siwis\nversion: 0.0.1\nname: Siwis\ndescription: >-\n  A French voice, Kokoro's only one, trained on the SIWIS French Speech\n  Synthesis Database, whose licence asks for its attribution.\nengine: kokoro\nmodel: kokoro-82m\nvoice: ff_siwis\nlanguages: [fr-FR]\nwhere: [server, machine]\nlicence:\n  weights: Apache-2.0\n  dataset: CC-BY-4.0\nattribution: >-\n  Trained on the SIWIS French Speech Synthesis Database, by Pierre-Edouard\n  Honnet, Alexandros Lazaridis and Philip N. Garner (Idiap Research Institute)\n  and Junichi Yamagishi (National Institute of Informatics, Japan, and the\n  University of Edinburgh), under CC BY 4.0.\nwatermark: false\nsample: Bonjour. Je lis les réponses à voix haute, phrase par phrase, à mesure qu'elles s'écrivent.\n",
};

export default SPECS;
