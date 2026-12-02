/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/** PAP Conversation Control: a redacted trace replayed step by step (see `traces/conversation-control.json`). */

import React from 'react';
import { PoppyTraceView, parsePoppyTrace } from './PoppyTraceView';
import trace from './traces/conversation-control.json';

const TRACE = parsePoppyTrace(trace);

const PoppyConversationControlView: React.FC = () => (
  <PoppyTraceView trace={TRACE} />
);

export default PoppyConversationControlView;
