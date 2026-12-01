/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * A chat's block on the Canvas: its face, its welcome,
 * its suggested questions, its commands and modes and its settings, edited where they are seen, in
 * the Agentspec's own fields (`chatBlock`). The face is chosen with the
 * profile's picker. Everything is a field or a button: nothing needs
 * a pointer.
 *
 * One card per concern, in a grid of two columns when there is room for
 * them and one when not (the user, 29 November 2026): *Welcome* (its face
 * and its first words), *Questions*, *Commands*, *Modes* and *Settings*.
 * Each says what it is for and how many it holds, draws what a person sees
 * of it, lists its items as rows opened in place to be changed, and offers
 * one action when it is empty. Every change goes through `onChange` at once,
 * so the page knows it has something to save.
 *
 * @module agents/composer/CanvasChatBlock
 */

import type { FormEvent, JSX, ReactNode } from 'react';
import { useState } from 'react';
import {
  Checkbox,
  FormControl,
  Heading,
  Label,
  Select,
  Text,
  TextInput,
  Textarea,
} from '@primer/react';
import { Box, Truncate } from '@datalayer/primer-addons';
import {
  ArrowSwitchIcon,
  CheckIcon,
  CommentDiscussionIcon,
  GearIcon,
  LightBulbIcon,
  TerminalIcon,
} from '@primer/octicons-react';
import { PrincipalAvatarPicker } from '@datalayer/core/lib/components/principal';
import type { AgentSpec } from '../../types/agentspecs';
import { AgentAvatar, faceOfAgentspec } from './AgentAvatar';
import type { AgentDraft } from './draft';
import {
  ConfigAddButton,
  ConfigAddForm,
  ConfigCard,
  ConfigEmpty,
  ConfigGrid,
  ConfigPreview,
  ConfigProblems,
  ConfigRemove,
  ConfigRow,
  ConfigRows,
  ConfigSubmit,
} from './ConfigCard';
import { VERDICT_TONES } from './tones';
import {
  CHAT_BLOCK_WORDS as WORDS,
  MAX_STARTERS,
  SETTING_TYPES,
  addCommand,
  addMode,
  addModeOption,
  addSetting,
  addStarter,
  chatBlockOf,
  chatBlockProblems,
  moveCommand,
  moveMode,
  moveSetting,
  moveStarter,
  optionsOf,
  removeCommand,
  removeMode,
  removeModeOption,
  removeSetting,
  removeStarter,
  writeAvatar,
  writeCommand,
  writeMode,
  writeModeOption,
  writeSetting,
  writeStarter,
  writeWelcome,
  type ChatSetting,
  type SettingType,
} from './chatBlock';

export type CanvasChatBlockProps = {
  definition: AgentDraft;
  disabled?: boolean;
  onChange: (next: AgentDraft) => void;
};

/** The cards, each the place its refusals are said. */
type Concern = 'welcome' | 'questions' | 'commands' | 'modes' | 'settings';

/** A number as typed: nothing typed is no number. */
const numberOf = (text: string): number | undefined => {
  const value = Number(text);
  return text.trim() === '' || Number.isNaN(value) ? undefined : value;
};

/** One line of a row's summary: cut at the row's width, the whole in its tooltip. */
function Line({
  text,
  empty,
  muted = false,
  mono = false,
  strong = false,
  missing = false,
}: {
  text: string;
  empty: string;
  muted?: boolean;
  mono?: boolean;
  strong?: boolean;
  /** Its emptiness is a problem: said in the Studio's red. */
  missing?: boolean;
}): JSX.Element {
  const words = text.trim();
  return (
    <Truncate
      title={words || empty}
      maxWidth="100%"
      sx={{
        display: 'block',
        fontSize: muted ? 0 : 1,
        color:
          !words && missing
            ? VERDICT_TONES['Not ready'].fg
            : muted || !words
              ? 'fg.muted'
              : 'fg.default',
        fontStyle: words ? 'normal' : 'italic',
        fontWeight: strong ? 'semibold' : 'normal',
        fontFamily: mono ? 'mono' : 'inherit',
      }}
    >
      {words || empty}
    </Truncate>
  );
}

/** What a setting starts at, set with the control of its type. */
function SettingDefault({
  setting,
  disabled,
  onChange,
}: {
  setting: ChatSetting;
  disabled: boolean;
  onChange: (value: ChatSetting['default']) => void;
}): JSX.Element {
  if (setting.type === 'toggle') {
    return (
      <FormControl disabled={disabled}>
        <Checkbox
          checked={setting.default === true}
          onChange={event => onChange(event.target.checked)}
        />
        <FormControl.Label>On at the start</FormControl.Label>
      </FormControl>
    );
  }
  if (setting.type === 'select') {
    return (
      <FormControl disabled={disabled}>
        <FormControl.Label>{WORDS.settingDefault}</FormControl.Label>
        <Select
          value={typeof setting.default === 'string' ? setting.default : ''}
          onChange={event => onChange(event.target.value || undefined)}
        >
          <Select.Option value="">Nothing chosen</Select.Option>
          {setting.options.map(option => (
            <Select.Option key={option} value={option}>
              {option}
            </Select.Option>
          ))}
        </Select>
      </FormControl>
    );
  }
  if (setting.type === 'text') {
    return (
      <FormControl disabled={disabled}>
        <FormControl.Label>{WORDS.settingDefault}</FormControl.Label>
        <TextInput
          block
          value={typeof setting.default === 'string' ? setting.default : ''}
          onChange={event => onChange(event.target.value || undefined)}
        />
      </FormControl>
    );
  }
  return (
    <FormControl disabled={disabled}>
      <FormControl.Label>{WORDS.settingDefault}</FormControl.Label>
      <TextInput
        type="number"
        sx={{ width: 96 }}
        value={
          typeof setting.default === 'number' ? String(setting.default) : ''
        }
        onChange={event => onChange(numberOf(event.target.value))}
      />
    </FormControl>
  );
}

/** What a setting starts at, in words, for its row. */
const settingStart = (setting: ChatSetting): string => {
  if (setting.type === 'toggle') {
    return setting.default === true ? 'on' : 'off';
  }
  if (setting.default === undefined || setting.default === '') {
    return 'nothing';
  }
  return `“${String(setting.default)}”`;
};

/** Fields side by side, folded under each other when narrow. */
function Fields({ children }: { children: ReactNode }): JSX.Element {
  return (
    <Box
      display="flex"
      flexDirection="row"
      gap={2}
      alignItems="flex-end"
      flexWrap="wrap"
      sx={{ '& > *': { flex: '1 1 160px', minWidth: 0 } }}
    >
      {children}
    </Box>
  );
}

export function CanvasChatBlock({
  definition,
  disabled = false,
  onChange,
}: CanvasChatBlockProps): JSX.Element {
  const [refusal, setRefusal] = useState<{
    where: Concern;
    text: string;
  } | null>(null);
  const [status, setStatus] = useState('');
  const [adding, setAdding] = useState<Partial<Record<Concern, boolean>>>({});
  const [starter, setStarter] = useState({ label: '', message: '' });
  const [setting, setSetting] = useState<{ label: string; type: SettingType }>({
    label: '',
    type: 'select',
  });
  // A select's choices as typed, kept while they are typed: a blank line is
  // not dropped under the cursor.
  const [optionsText, setOptionsText] = useState<Record<string, string>>({});
  const [command, setCommand] = useState({
    name: '',
    description: '',
    prompt: '',
  });
  const [mode, setMode] = useState({ label: '', options: '' });
  const [newOption, setNewOption] = useState<Record<string, string>>({});

  const spec = definition.spec;
  if (!spec) {
    throw new Error('A chat is drawn from its Agentspec.');
  }
  const block = chatBlockOf(spec);
  const problems = chatBlockProblems(spec);
  const problemsAt = (where: string) =>
    problems.filter(found => found.where === where).map(found => found.problem);
  const face = faceOfAgentspec(spec);

  /** Do it, or say why it cannot be done, in the card it was done in. */
  const attempt = (
    where: Concern,
    work: (spec: AgentSpec) => AgentSpec,
    said = '',
  ): boolean => {
    try {
      onChange({ ...definition, spec: work(spec) });
      setRefusal(null);
      setStatus(said);
      return true;
    } catch (error) {
      setRefusal({
        where,
        text: error instanceof Error ? error.message : String(error),
      });
      return false;
    }
  };
  const refusalIn = (where: Concern) =>
    refusal?.where === where ? refusal.text : undefined;
  const open = (where: Concern, value: boolean) => {
    setAdding(previous => ({ ...previous, [where]: value }));
    if (!value && refusal?.where === where) {
      setRefusal(null);
    }
  };

  const starterName = (index: number) => `suggested question ${index + 1}`;
  const settingName = (index: number) =>
    `setting “${block.settings[index].label || index + 1}”`;
  const modeName = (index: number) =>
    `the mode “${block.modes[index].label || index + 1}”`;

  return (
    <Box as="section" aria-labelledby="canvas-chat-block" mb={4}>
      <Box
        role="status"
        aria-live="polite"
        position="absolute"
        width="1px"
        height="1px"
        overflow="hidden"
        clip="rect(0 0 0 0)"
      >
        {status}
      </Box>
      <Box mb={3}>
        <Heading as="h3" id="canvas-chat-block" sx={{ fontSize: 3, m: 0 }}>
          {WORDS.heading}
        </Heading>
        <Text as="p" sx={{ color: 'fg.muted', fontSize: 1, m: 0, mt: 1 }}>
          {WORDS.about}
        </Text>
      </Box>

      <ConfigGrid label={WORDS.heading}>
        {/* Welcome: its face and what it says first, as its bubble. */}
        <ConfigCard
          icon={CommentDiscussionIcon}
          title={WORDS.welcomeCard}
          about={WORDS.welcomeCardAbout}
          refusal={refusalIn('welcome')}
        >
          <Box
            display="flex"
            flexDirection="row"
            gap={3}
            alignItems="flex-start"
            flexWrap="wrap"
          >
            <Box
              display="flex"
              flexDirection="column"
              alignItems="center"
              gap={2}
            >
              <AgentAvatar face={face} size="medium" ring />
              <PrincipalAvatarPicker
                value={block.avatar || undefined}
                disabled={disabled}
                onChange={value =>
                  attempt(
                    'welcome',
                    current => writeAvatar(current, value),
                    'Its face is changed.',
                  )
                }
              />
            </Box>
            <Box flex="1 1 200px" minWidth={0}>
              <FormControl disabled={disabled}>
                <FormControl.Label>{WORDS.welcome}</FormControl.Label>
                <Textarea
                  block
                  rows={4}
                  value={block.welcome}
                  placeholder={WORDS.welcomeEmpty}
                  sx={{ borderRadius: 'var(--borderRadius-large)' }}
                  onChange={event =>
                    attempt('welcome', current =>
                      writeWelcome(current, event.target.value),
                    )
                  }
                />
              </FormControl>
            </Box>
          </Box>
        </ConfigCard>

        {/* Questions: the buttons a person sees before the first message. */}
        <ConfigCard
          icon={LightBulbIcon}
          title={WORDS.questionsCard}
          about={WORDS.questionsCardAbout}
          count={block.starters.length}
          max={MAX_STARTERS}
          refusal={refusalIn('questions')}
        >
          {block.starters.length ? (
            <ConfigPreview label={WORDS.preview}>
              <Box display="flex" flexDirection="row" flexWrap="wrap" gap={2}>
                {block.starters.slice(0, MAX_STARTERS).map((item, index) => (
                  <Box
                    key={index}
                    px={3}
                    py={1}
                    border="1px solid"
                    borderColor="border.default"
                    borderRadius="full"
                    bg="canvas.default"
                    fontSize={1}
                    maxWidth="100%"
                  >
                    <Truncate title={item.summary ?? ''} maxWidth={220}>
                      {item.summary || '…'}
                    </Truncate>
                  </Box>
                ))}
              </Box>
            </ConfigPreview>
          ) : null}
          {block.starters.length ? (
            <ConfigRows label={WORDS.starters}>
              {block.starters.map((item, index) => (
                <ConfigRow
                  key={index}
                  what={starterName(index)}
                  index={index}
                  count={block.starters.length}
                  disabled={disabled}
                  problems={problemsAt(`starter:${index}`)}
                  summary={
                    <>
                      <Line
                        text={item.summary ?? ''}
                        empty="No words"
                        strong
                        missing
                      />
                      <Line
                        text={item.text}
                        empty="Sends nothing"
                        muted
                        missing
                      />
                    </>
                  }
                  editor={
                    <Fields>
                      <FormControl disabled={disabled}>
                        <FormControl.Label>
                          {WORDS.starterLabel}
                        </FormControl.Label>
                        <TextInput
                          block
                          autoFocus
                          value={item.summary ?? ''}
                          sx={{ borderRadius: 'var(--borderRadius-full)' }}
                          onChange={event =>
                            attempt('questions', current =>
                              writeStarter(current, index, {
                                summary: event.target.value,
                              }),
                            )
                          }
                        />
                      </FormControl>
                      <FormControl disabled={disabled}>
                        <FormControl.Label>
                          {WORDS.starterMessage}
                        </FormControl.Label>
                        <TextInput
                          block
                          value={item.text}
                          onChange={event =>
                            attempt('questions', current =>
                              writeStarter(current, index, {
                                text: event.target.value,
                              }),
                            )
                          }
                        />
                      </FormControl>
                    </Fields>
                  }
                  onMove={delta =>
                    attempt(
                      'questions',
                      current => moveStarter(current, index, delta),
                      `${starterName(index)} moved ${delta < 0 ? 'up' : 'down'}.`,
                    )
                  }
                  onRemove={() =>
                    attempt(
                      'questions',
                      current => removeStarter(current, index),
                      `${starterName(index)} removed.`,
                    )
                  }
                />
              ))}
            </ConfigRows>
          ) : null}
          <ConfigProblems problems={problemsAt('starters')} />
          {adding.questions ? (
            <ConfigAddForm
              label={WORDS.addStarter}
              submit={WORDS.addQuestion}
              disabled={disabled}
              onCancel={() => open('questions', false)}
              onSubmit={() => {
                if (
                  attempt(
                    'questions',
                    current =>
                      addStarter(current, {
                        summary: starter.label,
                        text: starter.message,
                      }),
                    `Suggested question “${starter.label.trim()}” added.`,
                  )
                ) {
                  setStarter({ label: '', message: '' });
                  open('questions', false);
                }
              }}
            >
              <Fields>
                <FormControl disabled={disabled}>
                  <FormControl.Label>{WORDS.starterLabel}</FormControl.Label>
                  <TextInput
                    block
                    autoFocus
                    value={starter.label}
                    placeholder="Pricing"
                    onChange={event =>
                      setStarter({ ...starter, label: event.target.value })
                    }
                  />
                </FormControl>
                <FormControl disabled={disabled}>
                  <FormControl.Label>{WORDS.starterMessage}</FormControl.Label>
                  <TextInput
                    block
                    value={starter.message}
                    placeholder="What does it cost for a team of five?"
                    onChange={event =>
                      setStarter({ ...starter, message: event.target.value })
                    }
                  />
                </FormControl>
              </Fields>
            </ConfigAddForm>
          ) : block.starters.length === 0 ? (
            <ConfigEmpty
              says={WORDS.questionsEmpty}
              action={WORDS.addQuestion}
              disabled={disabled}
              onAction={() => open('questions', true)}
            />
          ) : block.starters.length < MAX_STARTERS ? (
            <ConfigAddButton
              label={WORDS.addQuestion}
              disabled={disabled}
              onClick={() => open('questions', true)}
            />
          ) : (
            <Text as="p" sx={{ color: 'fg.muted', fontSize: 0, m: 0 }}>
              {`A chat offers at most ${MAX_STARTERS} suggested questions.`}
            </Text>
          )}
        </ConfigCard>

        {/* Commands: listed when / is typed. */}
        <ConfigCard
          icon={TerminalIcon}
          title={WORDS.commands}
          about={WORDS.commandsCardAbout}
          count={block.commands.length}
          refusal={refusalIn('commands')}
        >
          {block.commands.length ? (
            <ConfigPreview label={WORDS.preview}>
              <Box
                bg="canvas.overlay"
                border="1px solid"
                borderColor="border.default"
                borderRadius="medium"
                py={1}
              >
                {block.commands.map(item => (
                  <Box
                    key={item.name}
                    display="flex"
                    flexDirection="row"
                    alignItems="baseline"
                    gap={2}
                    px={2}
                    py={1}
                    minWidth={0}
                  >
                    <Text
                      sx={{ fontFamily: 'mono', fontSize: 1, flexShrink: 0 }}
                    >
                      /{item.name}
                    </Text>
                    <Box flex={1} minWidth={0}>
                      <Line
                        text={item.description}
                        empty="Says nothing"
                        muted
                      />
                    </Box>
                  </Box>
                ))}
              </Box>
            </ConfigPreview>
          ) : null}
          {block.commands.length ? (
            <ConfigRows label={WORDS.commands}>
              {block.commands.map((item, index) => (
                <ConfigRow
                  key={item.name}
                  what={`the command /${item.name}`}
                  index={index}
                  count={block.commands.length}
                  disabled={disabled}
                  problems={problemsAt(`command:${index}`)}
                  summary={
                    <>
                      <Line text={`/${item.name}`} empty="" mono strong />
                      <Line
                        text={item.prompt}
                        empty="Sends nothing"
                        muted
                        missing
                      />
                    </>
                  }
                  editor={
                    <>
                      <FormControl disabled={disabled}>
                        <FormControl.Label>
                          {WORDS.commandDescription}
                        </FormControl.Label>
                        <TextInput
                          block
                          autoFocus
                          value={item.description}
                          onChange={event =>
                            attempt('commands', current =>
                              writeCommand(current, index, {
                                description: event.target.value,
                              }),
                            )
                          }
                        />
                      </FormControl>
                      <FormControl disabled={disabled}>
                        <FormControl.Label>
                          {WORDS.commandPrompt}
                        </FormControl.Label>
                        <Textarea
                          block
                          rows={2}
                          value={item.prompt}
                          onChange={event =>
                            attempt('commands', current =>
                              writeCommand(current, index, {
                                prompt: event.target.value,
                              }),
                            )
                          }
                        />
                      </FormControl>
                    </>
                  }
                  onMove={delta =>
                    attempt(
                      'commands',
                      current => moveCommand(current, index, delta),
                      `The command /${item.name} moved ${delta < 0 ? 'up' : 'down'}.`,
                    )
                  }
                  onRemove={() =>
                    attempt(
                      'commands',
                      current => removeCommand(current, index),
                      `The command /${item.name} removed.`,
                    )
                  }
                />
              ))}
            </ConfigRows>
          ) : null}
          {adding.commands ? (
            <ConfigAddForm
              label={WORDS.addCommand}
              submit={WORDS.addCommand}
              disabled={disabled}
              onCancel={() => open('commands', false)}
              onSubmit={() => {
                if (
                  attempt(
                    'commands',
                    current => addCommand(current, command),
                    `The command /${command.name.trim()} added.`,
                  )
                ) {
                  setCommand({ name: '', description: '', prompt: '' });
                  open('commands', false);
                }
              }}
            >
              <Fields>
                <FormControl disabled={disabled}>
                  <FormControl.Label>{WORDS.commandName}</FormControl.Label>
                  <TextInput
                    block
                    autoFocus
                    leadingVisual="/"
                    value={command.name}
                    placeholder="summarise"
                    onChange={event =>
                      setCommand({ ...command, name: event.target.value })
                    }
                  />
                </FormControl>
                <FormControl disabled={disabled}>
                  <FormControl.Label>
                    {WORDS.commandDescription}
                  </FormControl.Label>
                  <TextInput
                    block
                    value={command.description}
                    placeholder="Summarise the conversation"
                    onChange={event =>
                      setCommand({
                        ...command,
                        description: event.target.value,
                      })
                    }
                  />
                </FormControl>
              </Fields>
              <FormControl disabled={disabled}>
                <FormControl.Label>{WORDS.commandPrompt}</FormControl.Label>
                <Textarea
                  block
                  rows={2}
                  placeholder="Summarise the conversation in five bullets. {input}"
                  value={command.prompt}
                  onChange={event =>
                    setCommand({ ...command, prompt: event.target.value })
                  }
                />
              </FormControl>
            </ConfigAddForm>
          ) : block.commands.length === 0 ? (
            <ConfigEmpty
              says={WORDS.commandsEmpty}
              action={WORDS.addCommand}
              disabled={disabled}
              onAction={() => open('commands', true)}
            />
          ) : (
            <ConfigAddButton
              label={WORDS.addCommand}
              disabled={disabled}
              onClick={() => open('commands', true)}
            />
          )}
        </ConfigCard>

        {/* Modes: a switch beside the chat, its options and what each tells the agent. */}
        <ConfigCard
          icon={ArrowSwitchIcon}
          title={WORDS.modes}
          about={WORDS.modesCardAbout}
          count={block.modes.length}
          refusal={refusalIn('modes')}
        >
          {block.modes.length ? (
            <ConfigRows label={WORDS.modes}>
              {block.modes.map((item, index) => {
                const starts = item.default ?? item.options[0]?.id;
                return (
                  <ConfigRow
                    key={item.id}
                    what={modeName(index)}
                    index={index}
                    count={block.modes.length}
                    disabled={disabled}
                    problems={problemsAt(`mode:${index}`)}
                    summary={
                      <Box display="flex" flexDirection="column" gap={1}>
                        <Line
                          text={item.label}
                          empty="No name"
                          strong
                          missing
                        />
                        {/* Its switch as a person sees it, the option it starts on marked. */}
                        <Box
                          display="flex"
                          flexDirection="row"
                          flexWrap="wrap"
                          gap={1}
                          role="list"
                          aria-label={`The options of ${modeName(index)}`}
                        >
                          {item.options.map(option => {
                            const first = option.id === starts;
                            return (
                              <Label
                                key={option.id}
                                role="listitem"
                                variant={first ? 'accent' : 'secondary'}
                                title={
                                  [
                                    option.description,
                                    option.instructions
                                      ? `The agent is told: ${option.instructions}`
                                      : '',
                                    option.model
                                      ? `Runs on ${option.model}`
                                      : '',
                                  ]
                                    .filter(Boolean)
                                    .join(' — ') || undefined
                                }
                              >
                                {first ? (
                                  <CheckIcon
                                    size={12}
                                    aria-label={WORDS.startsHere}
                                  />
                                ) : null}
                                <Box as="span" ml={first ? 1 : 0}>
                                  {option.label || '…'}
                                </Box>
                                {option.model ? (
                                  <Box as="span" ml={1} color="fg.muted">
                                    · {option.model}
                                  </Box>
                                ) : null}
                              </Label>
                            );
                          })}
                        </Box>
                      </Box>
                    }
                    editor={
                      <>
                        <Fields>
                          <FormControl disabled={disabled}>
                            <FormControl.Label>
                              {WORDS.modeLabel}
                            </FormControl.Label>
                            <TextInput
                              block
                              autoFocus
                              value={item.label}
                              onChange={event =>
                                attempt('modes', current =>
                                  writeMode(current, index, {
                                    label: event.target.value,
                                  }),
                                )
                              }
                            />
                            <FormControl.Caption>
                              Sent as “{item.id}”
                            </FormControl.Caption>
                          </FormControl>
                          <FormControl disabled={disabled}>
                            <FormControl.Label>
                              {WORDS.modeDefault}
                            </FormControl.Label>
                            <Select
                              block
                              value={item.default ?? ''}
                              onChange={event =>
                                attempt('modes', current =>
                                  writeMode(current, index, {
                                    default: event.target.value || undefined,
                                  }),
                                )
                              }
                            >
                              <Select.Option value="">Its first</Select.Option>
                              {item.options.map(option => (
                                <Select.Option
                                  key={option.id}
                                  value={option.id}
                                >
                                  {option.label}
                                </Select.Option>
                              ))}
                            </Select>
                          </FormControl>
                        </Fields>
                        <Box
                          as="ol"
                          m={0}
                          p={0}
                          display="flex"
                          flexDirection="column"
                          gap={2}
                          sx={{ listStyle: 'none' }}
                          aria-label={`The options of ${modeName(index)}`}
                        >
                          {item.options.map((option, optionIndex) => (
                            <Box
                              as="li"
                              key={option.id}
                              display="flex"
                              flexDirection="column"
                              gap={2}
                              p={2}
                              borderLeft="3px solid"
                              borderColor={
                                option.id === starts
                                  ? 'accent.emphasis'
                                  : 'border.default'
                              }
                              bg="canvas.default"
                              borderRadius="small"
                            >
                              <Box
                                display="flex"
                                flexDirection="row"
                                alignItems="flex-end"
                                gap={2}
                              >
                                <FormControl
                                  disabled={disabled}
                                  sx={{ flex: 1, minWidth: 0 }}
                                >
                                  <FormControl.Label>
                                    {WORDS.optionLabel}
                                  </FormControl.Label>
                                  <TextInput
                                    block
                                    value={option.label}
                                    onChange={event =>
                                      attempt('modes', current =>
                                        writeModeOption(
                                          current,
                                          index,
                                          optionIndex,
                                          { label: event.target.value },
                                        ),
                                      )
                                    }
                                  />
                                </FormControl>
                                {option.id === starts ? (
                                  <Label variant="accent" sx={{ mb: 2 }}>
                                    {WORDS.startsHere}
                                  </Label>
                                ) : null}
                                <ConfigRemove
                                  what={`the option “${option.label}”`}
                                  disabled={
                                    disabled || item.options.length <= 2
                                  }
                                  onRemove={() =>
                                    attempt(
                                      'modes',
                                      current =>
                                        removeModeOption(
                                          current,
                                          index,
                                          optionIndex,
                                        ),
                                      `The option “${option.label}” removed.`,
                                    )
                                  }
                                />
                              </Box>
                              <FormControl disabled={disabled}>
                                <FormControl.Label>
                                  {WORDS.optionDescription}
                                </FormControl.Label>
                                <TextInput
                                  block
                                  value={option.description ?? ''}
                                  onChange={event =>
                                    attempt('modes', current =>
                                      writeModeOption(
                                        current,
                                        index,
                                        optionIndex,
                                        { description: event.target.value },
                                      ),
                                    )
                                  }
                                />
                              </FormControl>
                              <FormControl disabled={disabled}>
                                <FormControl.Label>
                                  {WORDS.optionInstructions}
                                </FormControl.Label>
                                <Textarea
                                  block
                                  rows={2}
                                  value={option.instructions ?? ''}
                                  onChange={event =>
                                    attempt('modes', current =>
                                      writeModeOption(
                                        current,
                                        index,
                                        optionIndex,
                                        { instructions: event.target.value },
                                      ),
                                    )
                                  }
                                />
                              </FormControl>
                            </Box>
                          ))}
                        </Box>
                        <Box
                          as="form"
                          aria-label={`${WORDS.addOption} to ${modeName(index)}`}
                          onSubmit={(event: FormEvent) => {
                            event.preventDefault();
                            const label = newOption[item.id] ?? '';
                            if (
                              attempt(
                                'modes',
                                current => addModeOption(current, index, label),
                                `The option “${label.trim()}” added.`,
                              )
                            ) {
                              setNewOption(previous => ({
                                ...previous,
                                [item.id]: '',
                              }));
                            }
                          }}
                          display="flex"
                          flexDirection="row"
                          gap={2}
                          alignItems="flex-end"
                        >
                          <FormControl
                            disabled={disabled}
                            sx={{ flex: 1, minWidth: 0 }}
                          >
                            <FormControl.Label>
                              {WORDS.optionLabel}
                            </FormControl.Label>
                            <TextInput
                              block
                              value={newOption[item.id] ?? ''}
                              onChange={event =>
                                setNewOption(previous => ({
                                  ...previous,
                                  [item.id]: event.target.value,
                                }))
                              }
                            />
                          </FormControl>
                          <ConfigSubmit
                            label={WORDS.addOption}
                            disabled={disabled}
                          />
                        </Box>
                      </>
                    }
                    onMove={delta =>
                      attempt(
                        'modes',
                        current => moveMode(current, index, delta),
                        `${modeName(index)} moved ${delta < 0 ? 'up' : 'down'}.`,
                      )
                    }
                    onRemove={() =>
                      attempt(
                        'modes',
                        current => removeMode(current, index),
                        `The mode “${item.label}” removed.`,
                      )
                    }
                  />
                );
              })}
            </ConfigRows>
          ) : null}
          {adding.modes ? (
            <ConfigAddForm
              label={WORDS.addMode}
              submit={WORDS.addMode}
              disabled={disabled}
              onCancel={() => open('modes', false)}
              onSubmit={() => {
                if (
                  attempt(
                    'modes',
                    current =>
                      addMode(current, mode.label, optionsOf(mode.options)),
                    `The mode “${mode.label.trim()}” added.`,
                  )
                ) {
                  setMode({ label: '', options: '' });
                  open('modes', false);
                }
              }}
            >
              <FormControl disabled={disabled}>
                <FormControl.Label>{WORDS.modeLabel}</FormControl.Label>
                <TextInput
                  block
                  autoFocus
                  value={mode.label}
                  placeholder="Depth"
                  onChange={event =>
                    setMode({ ...mode, label: event.target.value })
                  }
                />
              </FormControl>
              <FormControl disabled={disabled}>
                <FormControl.Label>{WORDS.modeOptions}</FormControl.Label>
                <Textarea
                  block
                  rows={3}
                  placeholder={'Quick\nThorough'}
                  value={mode.options}
                  onChange={event =>
                    setMode({ ...mode, options: event.target.value })
                  }
                />
              </FormControl>
            </ConfigAddForm>
          ) : block.modes.length === 0 ? (
            <ConfigEmpty
              says={WORDS.modesEmpty}
              action={WORDS.addMode}
              disabled={disabled}
              onAction={() => open('modes', true)}
            />
          ) : (
            <ConfigAddButton
              label={WORDS.addMode}
              disabled={disabled}
              onClick={() => open('modes', true)}
            />
          )}
        </ConfigCard>

        {/* Settings: what a person may set, beside the chat. */}
        <ConfigCard
          icon={GearIcon}
          title={WORDS.settingsCard}
          about={WORDS.settingsCardAbout}
          count={block.settings.length}
          refusal={refusalIn('settings')}
        >
          {block.settings.length ? (
            <ConfigRows label={WORDS.settings}>
              {block.settings.map((item, index) => (
                <ConfigRow
                  key={item.id}
                  what={settingName(index)}
                  index={index}
                  count={block.settings.length}
                  disabled={disabled}
                  problems={problemsAt(`setting:${index}`)}
                  summary={
                    <>
                      <Line text={item.label} empty="No name" strong missing />
                      <Line
                        text={`${
                          SETTING_TYPES.find(type => type.type === item.type)
                            ?.says ?? item.type
                        }, at ${settingStart(item)} at the start · read as “${item.id}”`}
                        empty=""
                        muted
                      />
                    </>
                  }
                  editor={
                    <>
                      <Fields>
                        <FormControl disabled={disabled}>
                          <FormControl.Label>
                            {WORDS.settingLabel}
                          </FormControl.Label>
                          <TextInput
                            block
                            autoFocus
                            value={item.label}
                            onChange={event =>
                              attempt('settings', current =>
                                writeSetting(current, index, {
                                  label: event.target.value,
                                }),
                              )
                            }
                          />
                          <FormControl.Caption>
                            Read as “{item.id}”
                          </FormControl.Caption>
                        </FormControl>
                        <FormControl disabled={disabled}>
                          <FormControl.Label>
                            {WORDS.settingType}
                          </FormControl.Label>
                          <Select
                            block
                            value={item.type}
                            onChange={event =>
                              attempt('settings', current =>
                                writeSetting(current, index, {
                                  type: event.target.value as SettingType,
                                }),
                              )
                            }
                          >
                            {SETTING_TYPES.map(option => (
                              <Select.Option
                                key={option.type}
                                value={option.type}
                              >
                                {option.says}
                              </Select.Option>
                            ))}
                          </Select>
                        </FormControl>
                      </Fields>
                      <Fields>
                        {item.type === 'number' ? (
                          <>
                            <FormControl disabled={disabled}>
                              <FormControl.Label>
                                {WORDS.settingMin}
                              </FormControl.Label>
                              <TextInput
                                type="number"
                                sx={{ width: 96 }}
                                value={
                                  typeof item.min === 'number'
                                    ? String(item.min)
                                    : ''
                                }
                                onChange={event =>
                                  attempt('settings', current =>
                                    writeSetting(current, index, {
                                      min: numberOf(event.target.value),
                                    }),
                                  )
                                }
                              />
                            </FormControl>
                            <FormControl disabled={disabled}>
                              <FormControl.Label>
                                {WORDS.settingMax}
                              </FormControl.Label>
                              <TextInput
                                type="number"
                                sx={{ width: 96 }}
                                value={
                                  typeof item.max === 'number'
                                    ? String(item.max)
                                    : ''
                                }
                                onChange={event =>
                                  attempt('settings', current =>
                                    writeSetting(current, index, {
                                      max: numberOf(event.target.value),
                                    }),
                                  )
                                }
                              />
                            </FormControl>
                          </>
                        ) : null}
                        <SettingDefault
                          setting={item}
                          disabled={disabled}
                          onChange={value =>
                            attempt('settings', current =>
                              writeSetting(current, index, { default: value }),
                            )
                          }
                        />
                      </Fields>
                      {item.type === 'select' ? (
                        <FormControl disabled={disabled}>
                          <FormControl.Label>
                            {WORDS.settingOptions}
                          </FormControl.Label>
                          <Textarea
                            block
                            rows={3}
                            value={
                              optionsText[item.id] ?? item.options.join('\n')
                            }
                            onChange={event => {
                              const text = event.target.value;
                              setOptionsText(previous => ({
                                ...previous,
                                [item.id]: text,
                              }));
                              attempt('settings', current =>
                                writeSetting(current, index, {
                                  options: optionsOf(text),
                                }),
                              );
                            }}
                          />
                        </FormControl>
                      ) : null}
                    </>
                  }
                  onMove={delta =>
                    attempt(
                      'settings',
                      current => moveSetting(current, index, delta),
                      `${settingName(index)} moved ${delta < 0 ? 'up' : 'down'}.`,
                    )
                  }
                  onRemove={() =>
                    attempt(
                      'settings',
                      current => removeSetting(current, index),
                      `${settingName(index)} removed.`,
                    )
                  }
                />
              ))}
            </ConfigRows>
          ) : null}
          {adding.settings ? (
            <ConfigAddForm
              label={WORDS.addSetting}
              submit={WORDS.addSetting}
              disabled={disabled}
              onCancel={() => open('settings', false)}
              onSubmit={() => {
                if (
                  attempt(
                    'settings',
                    current => addSetting(current, setting.label, setting.type),
                    `Setting “${setting.label.trim()}” added.`,
                  )
                ) {
                  setSetting({ label: '', type: setting.type });
                  open('settings', false);
                }
              }}
            >
              <Fields>
                <FormControl disabled={disabled}>
                  <FormControl.Label>{WORDS.settingLabel}</FormControl.Label>
                  <TextInput
                    block
                    autoFocus
                    value={setting.label}
                    placeholder="Tone"
                    onChange={event =>
                      setSetting({ ...setting, label: event.target.value })
                    }
                  />
                </FormControl>
                <FormControl disabled={disabled}>
                  <FormControl.Label>{WORDS.settingType}</FormControl.Label>
                  <Select
                    block
                    value={setting.type}
                    onChange={event =>
                      setSetting({
                        ...setting,
                        type: event.target.value as SettingType,
                      })
                    }
                  >
                    {SETTING_TYPES.map(option => (
                      <Select.Option key={option.type} value={option.type}>
                        {option.says}
                      </Select.Option>
                    ))}
                  </Select>
                </FormControl>
              </Fields>
            </ConfigAddForm>
          ) : block.settings.length === 0 ? (
            <ConfigEmpty
              says={WORDS.settingsEmpty}
              action={WORDS.addSetting}
              disabled={disabled}
              onAction={() => open('settings', true)}
            />
          ) : (
            <ConfigAddButton
              label={WORDS.addSetting}
              disabled={disabled}
              onClick={() => open('settings', true)}
            />
          )}
        </ConfigCard>
      </ConfigGrid>
    </Box>
  );
}

export default CanvasChatBlock;
