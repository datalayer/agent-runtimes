/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Mediated Sign-In: a redacted trace replayed step by step (see `traces/mediated-sign-in.json`). */

import React from 'react';
import { PoppyTraceView, parsePoppyTrace } from './PoppyTraceView';
import trace from './traces/mediated-sign-in.json';

const TRACE = parsePoppyTrace(trace);

const PoppyMediatedSignInView: React.FC = () => (
  <PoppyTraceView trace={TRACE} />
);

export default PoppyMediatedSignInView;
