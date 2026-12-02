/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Operations: a redacted trace replayed step by step (see `traces/operations.json`). */

import React from 'react';
import { PoppyTraceView, parsePoppyTrace } from './PoppyTraceView';
import trace from './traces/operations.json';

const TRACE = parsePoppyTrace(trace);

const PoppyOperationsView: React.FC = () => <PoppyTraceView trace={TRACE} />;

export default PoppyOperationsView;
