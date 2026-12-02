/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP refresh tokens: a redacted trace replayed step by step (see `traces/account-tokens.json`). */

import React from 'react';
import { PoppyTraceView, parsePoppyTrace } from './PoppyTraceView';
import trace from './traces/account-tokens.json';

const TRACE = parsePoppyTrace(trace);

const PoppyAccountTokensView: React.FC = () => <PoppyTraceView trace={TRACE} />;

export default PoppyAccountTokensView;
