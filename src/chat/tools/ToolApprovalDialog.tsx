/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Tool approval dialog component.
 * Shows a dialog for HITL tool approval.
 *
 * @module chat/tools/ToolApprovalDialog
 */

import { useCallback, useMemo, useState } from 'react';
import { Box, Card } from '@datalayer/primer-addons';
import { Button, Text, Heading } from '@primer/react';
import { Dialog } from '@primer/react/experimental';
import { AlertIcon, ToolsIcon, CheckIcon, XIcon } from '@primer/octicons-react';
import { useChatWords } from '../ChatLanguage';
import { cutSaid } from '../../portable/approvalCard';
import { standsOf, withoutNotes } from '../../portable/approvals';

/**
 * ToolApprovalDialog props
 */
export interface ToolApprovalDialogProps {
  /** Whether dialog is open */
  isOpen: boolean;

  /** Tool name */
  toolName: string;

  /** Tool description */
  toolDescription?: string;

  /** Tool arguments */
  args: Record<string, unknown>;

  /** Callback when approved */
  onApprove: () => void;

  /** Callback when denied */
  onDeny: () => void;

  /** Callback when dialog closed */
  onClose: () => void;
}

/**
 * Tool Approval Dialog component
 */
export function ToolApprovalDialog({
  isOpen,
  toolName,
  toolDescription,
  args,
  onApprove,
  onDeny,
  onClose,
}: ToolApprovalDialogProps) {
  const chatText = useChatWords();
  // What approving stands for in this conversation, as the call asked says
  // it; never shown among its arguments.
  const stands = standsOf({ tool_args: args });
  const shown = useMemo(() => withoutNotes(args), [args]);
  const cut = cutSaid(args, chatText.argumentsCut);

  if (!isOpen) {
    return null;
  }

  return (
    <Dialog onClose={onClose} aria-labelledby="tool-approval-title">
      <Dialog.Header>
        <Box display="flex" alignItems="center" gap={2}>
          <AlertIcon size={16} />
          {chatText.approvalTitle}
        </Box>
      </Dialog.Header>

      <Box p={3}>
        {/* Tool info */}
        <Box mb={3}>
          <Box display="flex" alignItems="center" gap={2} mb={2}>
            <ToolsIcon size={20} />
            <Heading as="h4" sx={{ fontSize: 2 }}>
              {toolName}
            </Heading>
          </Box>

          {toolDescription && (
            <Text sx={{ color: 'fg.muted', fontSize: 1 }}>
              {toolDescription}
            </Text>
          )}
        </Box>

        {/* Arguments */}
        <Box mb={3}>
          <Text
            sx={{
              fontWeight: 'semibold',
              fontSize: 1,
              mb: 2,
              display: 'block',
            }}
          >
            {chatText.arguments}
          </Text>
          <Card
            border
            shadow="none"
            variant="subtle"
            as="pre"
            display="block"
            p={3}
            overflow="auto"
            maxHeight={200}
            fontSize={0}
          >
            {JSON.stringify(shown, null, 2)}
          </Card>
          {cut && (
            <Text
              as="p"
              sx={{ m: 0, mt: 2, fontSize: 1, color: 'attention.fg' }}
            >
              {cut}
            </Text>
          )}
        </Box>

        {/* Warning */}
        <Card border shadow="none" variant="attention" p={3} mb={3}>
          <Text sx={{ fontSize: 1 }}>{chatText.approvalWarning}</Text>
        </Card>

        {/* What approving does beyond this call */}
        {stands && (
          <Text
            sx={{ fontSize: 1, color: 'fg.muted', display: 'block', mb: 3 }}
          >
            {chatText.approvalStands(stands)}
          </Text>
        )}

        {/* Actions */}
        <Box display="flex" justifyContent="flex-end" gap={2}>
          <Button variant="danger" onClick={onDeny} leadingVisual={XIcon}>
            {chatText.deny}
          </Button>
          <Button
            variant="primary"
            onClick={onApprove}
            leadingVisual={CheckIcon}
          >
            {stands ? chatText.approveForConversation : chatText.approve}
          </Button>
        </Box>
      </Box>
    </Dialog>
  );
}

/**
 * Hook to manage tool approval dialog state
 */
export function useToolApprovalDialog() {
  const [state, setState] = useState<{
    isOpen: boolean;
    toolName: string;
    toolDescription?: string;
    args: Record<string, unknown>;
    resolve?: (approved: boolean) => void;
  }>({
    isOpen: false,
    toolName: '',
    args: {},
  });

  const requestApproval = useCallback(
    (
      toolName: string,
      args: Record<string, unknown>,
      toolDescription?: string,
    ): Promise<{ approved: boolean }> => {
      return new Promise(resolve => {
        setState({
          isOpen: true,
          toolName,
          toolDescription,
          args,
          resolve: approved => resolve({ approved }),
        });
      });
    },
    [],
  );

  const handleApprove = useCallback(() => {
    state.resolve?.(true);
    setState(prev => ({ ...prev, isOpen: false }));
  }, [state]);

  const handleDeny = useCallback(() => {
    state.resolve?.(false);
    setState(prev => ({ ...prev, isOpen: false }));
  }, [state]);

  const handleClose = useCallback(() => {
    state.resolve?.(false);
    setState(prev => ({ ...prev, isOpen: false }));
  }, [state]);

  return {
    isOpen: state.isOpen,
    toolName: state.toolName,
    toolDescription: state.toolDescription,
    args: state.args,
    requestApproval,
    handleApprove,
    handleDeny,
    handleClose,
  };
}

export default ToolApprovalDialog;
