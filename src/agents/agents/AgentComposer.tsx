/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's commands and modes in the composer.
 *
 * - Each of its **commands** is a workspace command (`AgentCommand`), listed
 *   in the composer's `/` menu (`composer`): picking it writes `/<name> `,
 *   and sending runs it — its prompt goes to the agent, the words typed
 *   after it in place of `{input}`.
 * - Its **modes** are switches beside the composer (`AgentSlots.promptAction`),
 *   one menu each; the option picked goes with every run as
 *   `forwardedProps.agent.modes` (`AgentRunProps`), and the runtime tells the
 *   agent its instructions, on the model it names, for that run.
 * - What a person may **send** without being asked
 *   (`interface.uploads`): told to the chat (`AgentChatExtras.uploads`),
 *   whose paper clip takes the kinds and sizes the Agentspec says
 *   (`chat/prompt/PromptAttachments`) — none for an agent whose page asks
 *   for its files. The runtime refuses again what was sent all the same.
 * - Its **profiles** (`interface.profiles`): a picker beside the
 *   composer, on the first unless another is picked. The profile picked goes
 *   with every run as `forwardedProps.agent.profile`, and its starters (else
 *   the agent's) are what the empty chat offers, by category
 *   (`AgentChatExtras.openers`). Once the first message is sent, the
 *   conversation keeps its profile: the picker says so and picks no other.
 *
 * Given the agent as the person reads it (`translatedAgentspec`),
 * its words are theirs; the composer's own, the chat's language's
 * (`useChatLanguage`).
 *
 * @module agents/agents/AgentComposer
 */

import { type JSX } from 'react';
import { ActionList, ActionMenu, Text } from '@primer/react';
import {
  computed,
  contribution,
  definePlugin,
  signal,
} from '@datalayer/reactor';
import { useSignalValue } from '@datalayer/reactor/react';
import type { AgentSpec, AgentSuggestionSpec } from '../../types/agentspecs';
import {
  AgentChatExtras,
  AgentCommand,
  AgentRunProps,
  AgentSlots,
  type ChatSuggestionItem,
  type AgentChatExtrasValue,
} from '../core';
import {
  commandPrompt,
  modeChoice,
  modeDefaults,
  profileChoice,
  startersFor,
} from './composer';
import { interfaceWords } from './language';
import { useChatLanguage } from '../../chat/ChatLanguage';
import { pageAsksFiles, uploadsOf } from './uploads';

/** The plugin's name, before the agent's id. */
export const AGENT_COMPOSER_PLUGIN_NAME =
  '@datalayer/agent-plugin-app-composer';

/** Starters as the empty chat offers them: each under its category. */
export function startersAsOpeners(
  starters: readonly AgentSuggestionSpec[],
): ChatSuggestionItem[] {
  return starters.map(starter => ({
    text: starter.summary || starter.text,
    message: starter.text,
    ...(starter.category ? { group: starter.category } : {}),
  }));
}

/**
 * Whether an agent needs its composer plugin: commands, modes,
 * uploads or profiles to offer there.
 */
export const needsAgentComposer = (app: AgentSpec): boolean =>
  (app.interface.commands ?? []).length > 0 ||
  (app.interface.modes ?? []).length > 0 ||
  (app.interface.profiles ?? []).length > 0 ||
  Boolean(app.interface.uploads) ||
  pageAsksFiles(app);

/**
 * The plugin that puts an agent's commands in the composer's `/` menu
 * and its modes, its profiles and its paper clip beside the composer.
 * Nothing for an agent with none: its plugin contributes nothing.
 */
export function defineAgentComposerPlugin(app: AgentSpec) {
  const profiles = app.interface.profiles ?? [];
  /** The profile picked, and whether the conversation has started with it. */
  const profile = signal<string | undefined>(profileChoice(app)?.id);
  const started = signal(false);
  const openers = computed<AgentChatExtrasValue>(() => ({
    openers: startersAsOpeners(startersFor(app, profile.value)),
  }));

  function ProfilePicker(): JSX.Element | null {
    // In the chat's language, as the chat's own words.
    const words = interfaceWords(useChatLanguage());
    const now = profileChoice(app, useSignalValue(profile));
    const kept = useSignalValue(started);
    if (!now) {
      return null;
    }
    const said = `${words.profile}: ${now.label}`;
    if (kept) {
      return (
        <Text
          title={`${said} (${words.profileKept})`}
          sx={{ fontSize: 0, color: 'fg.muted', px: 2 }}
        >
          {said}
        </Text>
      );
    }
    return (
      <ActionMenu>
        <ActionMenu.Button size="small" variant="invisible" aria-label={said}>
          {said}
        </ActionMenu.Button>
        <ActionMenu.Overlay width="medium">
          <ActionList selectionVariant="single">
            <ActionList.Group>
              <ActionList.GroupHeading>{words.profile}</ActionList.GroupHeading>
              {profiles.map(item => (
                <ActionList.Item
                  key={item.id}
                  selected={item.id === now.id}
                  onSelect={() => {
                    profile.value = profileChoice(app, item.id)?.id;
                  }}
                >
                  {item.label}
                  {item.description ? (
                    <ActionList.Description variant="block">
                      {item.description}
                    </ActionList.Description>
                  ) : null}
                </ActionList.Item>
              ))}
            </ActionList.Group>
          </ActionList>
        </ActionMenu.Overlay>
      </ActionMenu>
    );
  }

  const modes = app.interface.modes ?? [];
  /** The option of each mode the person is in. */
  const chosen = signal<Record<string, string>>(modeDefaults(app));

  function ModeSwitches(): JSX.Element | null {
    const now = useSignalValue(chosen);
    return (
      <>
        {modes.map(mode => {
          const on =
            mode.options.find(option => option.id === now[mode.id]) ??
            mode.options[0];
          return (
            <ActionMenu key={mode.id}>
              <ActionMenu.Button
                size="small"
                variant="invisible"
                aria-label={`${mode.label}: ${on.label}`}
              >
                {mode.label}: {on.label}
              </ActionMenu.Button>
              <ActionMenu.Overlay width="medium">
                <ActionList selectionVariant="single">
                  <ActionList.Group>
                    <ActionList.GroupHeading>
                      {mode.label}
                    </ActionList.GroupHeading>
                    {mode.options.map(option => (
                      <ActionList.Item
                        key={option.id}
                        selected={option.id === on.id}
                        onSelect={() => {
                          chosen.value = modeChoice(app, {
                            ...chosen.peek(),
                            [mode.id]: option.id,
                          });
                        }}
                      >
                        {option.label}
                        {option.description ? (
                          <ActionList.Description variant="block">
                            {option.description}
                          </ActionList.Description>
                        ) : null}
                      </ActionList.Item>
                    ))}
                  </ActionList.Group>
                </ActionList>
              </ActionMenu.Overlay>
            </ActionMenu>
          );
        })}
      </>
    );
  }

  /** What its composer's paper clip takes, told to the chat; none when its page asks for its files. */
  const tellsUploads = Boolean(app.interface.uploads) || pageAsksFiles(app);
  const uploadsTold = computed<AgentChatExtrasValue>(() => ({
    uploads: uploadsOf(app),
  }));

  return definePlugin({
    name: `${AGENT_COMPOSER_PLUGIN_NAME}-${app.id}`,
    displayName: `${app.name}: commands, modes, profiles and uploads`,
    description: `The commands, modes, profiles and files ${app.name} takes in its composer.`,
    octicon: 'command-palette',
    emoji: '\u{2318}',
    contributes: [
      ...(profiles.length > 0
        ? [
            contribution(
              AgentRunProps,
              {
                id: 'app-profile',
                // Sent with every run; from the first, the conversation keeps it.
                props: () => {
                  started.value = true;
                  return { agent: { profile: profile.peek() } };
                },
              },
              { id: 'app-profile' },
            ),
            contribution(
              AgentChatExtras,
              { id: 'app-profile-starters', extras: openers },
              { id: 'app-profile-starters' },
            ),
          ]
        : []),
      ...(app.interface.commands ?? []).map(command =>
        contribution(
          AgentCommand,
          {
            name: command.name,
            description: command.description,
            group: app.name,
            composer: true,
            run: async ({ argv }) => ({ prompt: commandPrompt(command, argv) }),
          },
          { id: `app-command-${command.name}` },
        ),
      ),
      ...(modes.length > 0
        ? [
            contribution(
              AgentRunProps,
              {
                id: 'app-modes',
                props: () => ({ agent: { modes: { ...chosen.peek() } } }),
              },
              { id: 'app-modes' },
            ),
          ]
        : []),
      ...(tellsUploads
        ? [
            contribution(
              AgentChatExtras,
              { id: 'app-uploads', extras: uploadsTold },
              { id: 'app-uploads' },
            ),
          ]
        : []),
    ],
    build: () => ({
      components: [
        ...(profiles.length > 0
          ? [
              {
                id: 'app-profile',
                slot: AgentSlots.promptAction,
                order: 3,
                Component: ProfilePicker,
              },
            ]
          : []),
        ...(modes.length > 0
          ? [
              {
                id: 'app-modes',
                slot: AgentSlots.promptAction,
                order: 5,
                Component: ModeSwitches,
              },
            ]
          : []),
      ],
    }),
  });
}
