/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * An agent's own UI, built in the Studio: its cards, buttons and indicators
 * (`customUi` on its spec), found in the UI section of the Canvas beside the
 * UI plugins it is given.
 *
 * The section lists them and opens the editor: the list, New card, New button
 * and New indicator; the form of the one selected (its name, the tool it
 * reads among the agent's, a card's values and actions, an icon, where it
 * stands, the value an indicator shows); and beside the form, the entry drawn
 * by the components that draw it in a chat, over a sample result the builder
 * edits as JSON. What `validateCustomUi` finds wrong is said where it is
 * built, and the page does not save while anything is.
 *
 * Every change is the spec with its new list, handed to the page as one
 * change; the sample result is the editor's own, never saved.
 *
 * @module agents/composer/CustomUiEditor
 */

import type { JSX } from 'react';
import { useMemo, useState } from 'react';
import {
  ActionList,
  Button,
  Dialog,
  Flash,
  FormControl,
  IconButton,
  Select,
  Text,
  TextInput,
  Textarea,
} from '@primer/react';
import { Box } from '@datalayer/primer-addons';
import {
  CommentIcon,
  PlusIcon,
  PulseIcon,
  TrashIcon,
  ZapIcon,
  type Icon,
} from '@primer/octicons-react';
import type { AgentSpec, CustomUi } from '../../types/agentspecs';
import {
  CUSTOM_UI_FORMATS,
  CUSTOM_UI_ICONS,
  CUSTOM_UI_KINDS,
  CUSTOM_UI_LIMITS,
  CUSTOM_UI_PLACEMENTS,
  CustomUiButton,
  CustomUiIndicator,
  CustomUiMessageCard,
  validateCustomUi,
} from '../plugins/custom-ui';
import {
  CUSTOM_UI_EDITOR_WORDS,
  CUSTOM_UI_KIND_WORDS,
  customUiDetailOf,
  customUiOf,
  definitionOf,
  formOf,
  readSample,
  sampleTextOf,
  toolsKnownOf,
  withActionAdded,
  withActionRemoved,
  withActionSet,
  withCustomUi,
  withCustomUiAdded,
  withCustomUiRemoved,
  withCustomUiReplaced,
  withFieldAdded,
  withFieldRemoved,
  withFieldSet,
  type CustomUiForm,
  type CustomUiKind,
} from './customUiEditing';

const KIND_ICONS: Record<CustomUiKind, Icon> = {
  message: CommentIcon,
  button: ZapIcon,
  indicator: PulseIcon,
};

/** The octicon names an entry may show, as the renderers draw them. */
const ICON_NAMES: readonly string[] = CUSTOM_UI_ICONS;

/** The tool a card or an indicator reads: one of the agent's, or another by name. */
function ToolChoice({
  value,
  tools,
  disabled,
  onChange,
}: {
  value: string;
  tools: readonly string[];
  disabled: boolean;
  onChange: (tool: string) => void;
}): JSX.Element {
  const known = tools.includes(value);
  const [byName, setByName] = useState(!known && value !== '');
  return (
    <FormControl disabled={disabled}>
      <FormControl.Label>The tool it reads</FormControl.Label>
      {tools.length ? (
        <Select
          block
          value={byName ? '\u0000' : value}
          onChange={event => {
            const chosen = event.target.value;
            if (chosen === '\u0000') {
              setByName(true);
            } else {
              setByName(false);
              onChange(chosen);
            }
          }}
        >
          <Select.Option value="">Choose a tool</Select.Option>
          {tools.map(tool => (
            <Select.Option key={tool} value={tool}>
              {tool}
            </Select.Option>
          ))}
          <Select.Option value={'\u0000'}>
            {CUSTOM_UI_EDITOR_WORDS.anotherTool}
          </Select.Option>
        </Select>
      ) : null}
      {byName || !tools.length ? (
        <TextInput
          block
          aria-label="The tool's name"
          placeholder="get_order"
          value={value}
          onChange={event => onChange(event.target.value)}
          sx={{ mt: tools.length ? 1 : 0 }}
        />
      ) : null}
      <FormControl.Caption>
        Drawn when this tool returns: its result is what the values are read
        from.
      </FormControl.Caption>
    </FormControl>
  );
}

/** The form of one entry: what its kind holds, nothing more. */
function CustomUiFormFields({
  form,
  tools,
  disabled,
  onChange,
}: {
  form: CustomUiForm;
  tools: readonly string[];
  disabled: boolean;
  onChange: (next: CustomUiForm) => void;
}): JSX.Element {
  const set = (change: Partial<CustomUiForm>) =>
    onChange({ ...form, ...change });
  const iconChoice = (
    <FormControl disabled={disabled}>
      <FormControl.Label>Icon</FormControl.Label>
      <Select
        block
        value={form.icon}
        onChange={event => set({ icon: event.target.value })}
      >
        <Select.Option value="">None</Select.Option>
        {ICON_NAMES.map(name => (
          <Select.Option key={name} value={name}>
            {name}
          </Select.Option>
        ))}
      </Select>
    </FormControl>
  );
  const placementChoice = (
    <FormControl disabled={disabled}>
      <FormControl.Label>Where it stands</FormControl.Label>
      <Select
        block
        value={form.placement}
        onChange={event =>
          set({ placement: event.target.value as CustomUiForm['placement'] })
        }
      >
        <Select.Option value="">Its kind’s place</Select.Option>
        {CUSTOM_UI_PLACEMENTS.map(placement => (
          <Select.Option key={placement} value={placement}>
            {placement}
          </Select.Option>
        ))}
      </Select>
    </FormControl>
  );
  return (
    <Box display="grid" gap={3} data-custom-ui-form={form.kind}>
      <FormControl disabled={disabled}>
        <FormControl.Label>Name</FormControl.Label>
        <TextInput
          block
          value={form.name}
          maxLength={CUSTOM_UI_LIMITS.name}
          onChange={event => set({ name: event.target.value })}
        />
        <FormControl.Caption>
          {CUSTOM_UI_KIND_WORDS[form.kind].says}
        </FormControl.Caption>
      </FormControl>
      {form.kind === 'message' || form.kind === 'indicator' ? (
        <ToolChoice
          value={form.tool}
          tools={tools}
          disabled={disabled}
          onChange={tool => set({ tool })}
        />
      ) : null}
      {form.kind === 'message' ? (
        <>
          <Box data-custom-ui-fields={form.fields.length}>
            <Text as="div" sx={{ fontSize: 1, fontWeight: 'semibold', mb: 1 }}>
              Values
            </Text>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 0, mb: 2 }}>
              Each a label and where its value is in the result, as a dotted
              path: order.total.
            </Text>
            {form.fields.map((field, index) => (
              <Box
                key={index}
                display="grid"
                gap={1}
                mb={2}
                sx={{
                  gridTemplateColumns: '1fr 1fr 110px auto',
                  alignItems: 'center',
                }}
              >
                <TextInput
                  aria-label={`Value ${index + 1}: its label`}
                  placeholder="Total"
                  value={field.label}
                  disabled={disabled}
                  onChange={event =>
                    onChange(
                      withFieldSet(form, index, { label: event.target.value }),
                    )
                  }
                />
                <TextInput
                  aria-label={`Value ${index + 1}: its path`}
                  placeholder="order.total"
                  value={field.path}
                  disabled={disabled}
                  onChange={event =>
                    onChange(
                      withFieldSet(form, index, { path: event.target.value }),
                    )
                  }
                />
                <Select
                  aria-label={`Value ${index + 1}: its format`}
                  value={field.format ?? 'text'}
                  disabled={disabled}
                  onChange={event =>
                    onChange(
                      withFieldSet(form, index, {
                        format: event.target
                          .value as (typeof CUSTOM_UI_FORMATS)[number],
                      }),
                    )
                  }
                >
                  {CUSTOM_UI_FORMATS.map(format => (
                    <Select.Option key={format} value={format}>
                      {format}
                    </Select.Option>
                  ))}
                </Select>
                <IconButton
                  icon={TrashIcon}
                  aria-label={`Remove value ${index + 1}`}
                  size="small"
                  variant="invisible"
                  disabled={disabled}
                  onClick={() => onChange(withFieldRemoved(form, index))}
                />
              </Box>
            ))}
            <Button
              size="small"
              leadingVisual={PlusIcon}
              disabled={
                disabled || form.fields.length >= CUSTOM_UI_LIMITS.fields
              }
              onClick={() => onChange(withFieldAdded(form))}
            >
              Add a value
            </Button>
          </Box>
          <Box data-custom-ui-actions={form.actions.length}>
            <Text as="div" sx={{ fontSize: 1, fontWeight: 'semibold', mb: 1 }}>
              Actions
            </Text>
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 0, mb: 2 }}>
              {`Up to ${CUSTOM_UI_LIMITS.actions}. A click sends the turn in the person’s name, {{path}} filled from the result: they see it sent.`}
            </Text>
            {form.actions.map((action, index) => (
              <Box
                key={index}
                display="grid"
                gap={1}
                mb={2}
                sx={{
                  gridTemplateColumns: '140px 1fr auto',
                  alignItems: 'center',
                }}
              >
                <TextInput
                  aria-label={`Action ${index + 1}: its label`}
                  placeholder="Track it"
                  value={action.label}
                  disabled={disabled}
                  onChange={event =>
                    onChange(
                      withActionSet(form, index, { label: event.target.value }),
                    )
                  }
                />
                <TextInput
                  aria-label={`Action ${index + 1}: the turn it sends`}
                  placeholder="Track order {{order.id}}"
                  value={action.send}
                  disabled={disabled}
                  onChange={event =>
                    onChange(
                      withActionSet(form, index, { send: event.target.value }),
                    )
                  }
                />
                <IconButton
                  icon={TrashIcon}
                  aria-label={`Remove action ${index + 1}`}
                  size="small"
                  variant="invisible"
                  disabled={disabled}
                  onClick={() => onChange(withActionRemoved(form, index))}
                />
              </Box>
            ))}
            <Button
              size="small"
              leadingVisual={PlusIcon}
              disabled={
                disabled || form.actions.length >= CUSTOM_UI_LIMITS.actions
              }
              onClick={() => onChange(withActionAdded(form))}
            >
              Add an action
            </Button>
          </Box>
        </>
      ) : null}
      {form.kind === 'button' ? (
        <>
          <FormControl disabled={disabled}>
            <FormControl.Label>The turn it sends</FormControl.Label>
            <Textarea
              block
              rows={2}
              value={form.send}
              placeholder="Show me my open orders"
              onChange={event => set({ send: event.target.value })}
            />
            <FormControl.Caption>
              Sent in the person’s name when they click, and shown in the
              conversation as theirs.
            </FormControl.Caption>
          </FormControl>
          {iconChoice}
          {placementChoice}
        </>
      ) : null}
      {form.kind === 'indicator' ? (
        <>
          <FormControl disabled={disabled}>
            <FormControl.Label>The value it shows</FormControl.Label>
            <TextInput
              block
              placeholder="budget.left"
              value={form.path}
              onChange={event => set({ path: event.target.value })}
            />
            <FormControl.Caption>
              Its dotted path in the tool’s last result.
            </FormControl.Caption>
          </FormControl>
          <FormControl disabled={disabled}>
            <FormControl.Label>Format</FormControl.Label>
            <Select
              block
              value={form.format}
              onChange={event =>
                set({ format: event.target.value as CustomUiForm['format'] })
              }
            >
              <Select.Option value="">text</Select.Option>
              {CUSTOM_UI_FORMATS.filter(format => format !== 'text').map(
                format => (
                  <Select.Option key={format} value={format}>
                    {format}
                  </Select.Option>
                ),
              )}
            </Select>
          </FormControl>
          {iconChoice}
          {placementChoice}
        </>
      ) : null}
    </Box>
  );
}

/** The entry drawn as a chat draws it, over the sample result the builder edits. */
function CustomUiPreview({
  entry,
  sample,
  onSample,
}: {
  entry: CustomUi;
  sample: string;
  onSample: (text: string) => void;
}): JSX.Element {
  const [sent, setSent] = useState('');
  const read = readSample(sample);
  const result = read.ok ? read.value : undefined;
  // Nothing is sent from the Studio: the turn a click would send is said under the preview.
  const onSend = (turn: string): boolean => {
    setSent(turn);
    return true;
  };
  return (
    <Box display="grid" gap={3} data-custom-ui-preview={entry.id}>
      <Box>
        <Text as="div" sx={{ fontSize: 1, fontWeight: 'semibold', mb: 2 }}>
          {CUSTOM_UI_EDITOR_WORDS.preview}
        </Text>
        <Box
          p={3}
          sx={{
            border: '1px dashed',
            borderColor: 'border.default',
            borderRadius: 2,
            bg: 'canvas.subtle',
          }}
        >
          {entry.kind === 'message' ? (
            <CustomUiMessageCard
              definition={entry}
              result={result}
              onSend={onSend}
            />
          ) : entry.kind === 'button' ? (
            <CustomUiButton definition={entry} onSend={onSend} />
          ) : (
            <CustomUiIndicator definition={entry} result={result} />
          )}
        </Box>
        {sent ? (
          <Text
            as="p"
            sx={{ fontSize: 0, color: 'fg.muted', mt: 1, mb: 0 }}
            data-custom-ui-sent=""
          >
            {CUSTOM_UI_EDITOR_WORDS.wouldSend(sent)}
          </Text>
        ) : null}
      </Box>
      {entry.kind === 'button' ? null : (
        <FormControl>
          <FormControl.Label>{CUSTOM_UI_EDITOR_WORDS.sample}</FormControl.Label>
          <Textarea
            block
            rows={8}
            value={sample}
            onChange={event => onSample(event.target.value)}
            sx={{ fontFamily: 'mono', fontSize: 0 }}
          />
          {read.ok ? (
            <FormControl.Caption>
              {CUSTOM_UI_EDITOR_WORDS.sampleSays}
            </FormControl.Caption>
          ) : (
            <FormControl.Validation variant="error">
              {read.problem}
            </FormControl.Validation>
          )}
          <Button
            size="small"
            sx={{ mt: 1 }}
            onClick={() => onSample(sampleTextOf(entry))}
          >
            {CUSTOM_UI_EDITOR_WORDS.sampleFill}
          </Button>
        </FormControl>
      )}
    </Box>
  );
}

/** What `validateCustomUi` finds wrong, in its sentences. */
function CustomUiProblems({
  problems,
}: {
  problems: readonly string[];
}): JSX.Element | null {
  return problems.length ? (
    <Flash
      variant="warning"
      sx={{ mb: 2 }}
      data-custom-ui-problems={problems.length}
    >
      <Text as="p" sx={{ m: 0, mb: 1, fontSize: 1, fontWeight: 'semibold' }}>
        {CUSTOM_UI_EDITOR_WORDS.blocked(problems.length)}
      </Text>
      {problems.map(problem => (
        <Text as="p" key={problem} sx={{ m: 0, fontSize: 1 }}>
          {problem}
        </Text>
      ))}
    </Flash>
  ) : null;
}

export type CustomUiEditorProps = {
  /** The agent whose own UI is built. */
  spec: AgentSpec;
  disabled?: boolean;
  /** The spec with its new list, and what the change did, in a line. */
  onChange: (next: AgentSpec, says: string) => void;
};

/** The editor: the list, the form of the one selected, its preview. */
export function CustomUiEditor({
  spec,
  disabled = false,
  onChange,
  initial,
}: CustomUiEditorProps & { initial?: string }): JSX.Element {
  const list = customUiOf(spec);
  const tools = useMemo(() => toolsKnownOf(spec), [spec]);
  const problems = useMemo(() => validateCustomUi(list), [list]);
  const [selected, setSelected] = useState<string>(
    initial ?? list[0]?.id ?? '',
  );
  const entry = list.find(each => each.id === selected) ?? list[0];
  // The sample result of each entry, by its id: the editor's own, never saved.
  const [samples, setSamples] = useState<Record<string, string>>({});
  const write = (next: CustomUi[], says: string) =>
    onChange(withCustomUi(spec, next), says);
  const add = (kind: CustomUiKind) => {
    const added = withCustomUiAdded(list, kind, ICON_NAMES);
    if (added.id) {
      write(added.list, `Added a ${CUSTOM_UI_KIND_WORDS[kind].one}.`);
      setSelected(added.id);
    }
  };
  const remove = (target: CustomUi) => {
    const next = withCustomUiRemoved(list, target.id);
    write(next, `Removed ${target.name || 'it'}.`);
    if (selected === target.id) {
      setSelected(next[0]?.id ?? '');
    }
  };
  const full = list.length >= CUSTOM_UI_LIMITS.perAgent;
  return (
    <Box data-custom-ui-editor={list.length}>
      <CustomUiProblems problems={problems} />
      <Box
        display="grid"
        gap={3}
        sx={{
          gridTemplateColumns: [
            '1fr',
            '1fr',
            '220px minmax(0, 1fr) minmax(0, 1fr)',
          ],
          alignItems: 'start',
        }}
      >
        <Box>
          {list.length ? (
            <ActionList variant="full" sx={{ mb: 2 }}>
              {list.map(each => {
                const KindIcon = KIND_ICONS[each.kind];
                return (
                  <ActionList.Item
                    key={each.id}
                    active={entry?.id === each.id}
                    onSelect={() => setSelected(each.id)}
                    data-custom-ui-entry={each.id}
                  >
                    <ActionList.LeadingVisual>
                      <KindIcon />
                    </ActionList.LeadingVisual>
                    {each.name || each.id}
                    <ActionList.Description variant="block">
                      {customUiDetailOf(each)}
                    </ActionList.Description>
                  </ActionList.Item>
                );
              })}
            </ActionList>
          ) : (
            <Text as="p" sx={{ fontSize: 1, color: 'fg.muted', mt: 0 }}>
              {CUSTOM_UI_EDITOR_WORDS.none}
            </Text>
          )}
          <Box display="grid" gap={1}>
            {CUSTOM_UI_KINDS.map(kind => (
              <Button
                key={kind}
                size="small"
                leadingVisual={KIND_ICONS[kind]}
                disabled={disabled || full}
                onClick={() => add(kind)}
                data-custom-ui-add={kind}
              >
                {CUSTOM_UI_KIND_WORDS[kind].add}
              </Button>
            ))}
          </Box>
          {full ? (
            <Text as="p" sx={{ fontSize: 0, color: 'fg.muted' }}>
              {CUSTOM_UI_EDITOR_WORDS.full(CUSTOM_UI_LIMITS.perAgent)}
            </Text>
          ) : null}
        </Box>
        {entry ? (
          <>
            <Box>
              <CustomUiFormFields
                key={entry.id}
                form={formOf(entry)}
                tools={tools}
                disabled={disabled}
                onChange={form =>
                  write(
                    withCustomUiReplaced(list, entry.id, definitionOf(form)),
                    `Set ${form.name || form.id}.`,
                  )
                }
              />
              <Button
                size="small"
                variant="danger"
                leadingVisual={TrashIcon}
                sx={{ mt: 3 }}
                disabled={disabled}
                onClick={() => remove(entry)}
              >
                {`${CUSTOM_UI_EDITOR_WORDS.remove} this ${CUSTOM_UI_KIND_WORDS[entry.kind].one}`}
              </Button>
            </Box>
            <CustomUiPreview
              key={entry.id}
              entry={entry}
              sample={samples[entry.id] ?? sampleTextOf(entry)}
              onSample={text =>
                setSamples(was => ({ ...was, [entry.id]: text }))
              }
            />
          </>
        ) : null}
      </Box>
    </Box>
  );
}

/**
 * Its own UI in the Canvas's UI section: what it has, in a line each, what is
 * wrong with it, and the editor, opened in a dialog wide enough for the form
 * and its preview.
 */
export function CustomUiSection({
  spec,
  disabled = false,
  onChange,
}: CustomUiEditorProps): JSX.Element {
  const list = customUiOf(spec);
  const problems = useMemo(() => validateCustomUi(list), [list]);
  const [open, setOpen] = useState<{ id?: string } | null>(null);
  return (
    <Box data-custom-ui-section={list.length} mb={2}>
      <Text
        as="div"
        sx={{
          fontSize: 0,
          color: 'fg.muted',
          textTransform: 'uppercase',
          letterSpacing: '0.06em',
          mt: 2,
          mb: 1,
        }}
      >
        {CUSTOM_UI_EDITOR_WORDS.title}
      </Text>
      <Text as="p" sx={{ fontSize: 0, color: 'fg.muted', mt: 0, mb: 1 }}>
        {CUSTOM_UI_EDITOR_WORDS.note}
      </Text>
      {problems.length ? (
        <Text as="p" sx={{ fontSize: 0, color: 'attention.fg', mt: 0, mb: 1 }}>
          {CUSTOM_UI_EDITOR_WORDS.blocked(problems.length)} {problems[0]}
        </Text>
      ) : null}
      {list.length ? (
        <ActionList variant="full" sx={{ mb: 1 }}>
          {list.map(each => {
            const KindIcon = KIND_ICONS[each.kind];
            return (
              <ActionList.Item
                key={each.id}
                onSelect={() => setOpen({ id: each.id })}
              >
                <ActionList.LeadingVisual>
                  <KindIcon />
                </ActionList.LeadingVisual>
                {each.name || each.id}
                <ActionList.Description variant="block">
                  {customUiDetailOf(each)}
                </ActionList.Description>
              </ActionList.Item>
            );
          })}
        </ActionList>
      ) : null}
      <Button size="small" leadingVisual={PlusIcon} onClick={() => setOpen({})}>
        {CUSTOM_UI_EDITOR_WORDS.open}
      </Button>
      {open ? (
        <Dialog
          title={CUSTOM_UI_EDITOR_WORDS.dialog}
          subtitle={CUSTOM_UI_EDITOR_WORDS.note}
          width="xlarge"
          onClose={() => setOpen(null)}
        >
          <CustomUiEditor
            spec={spec}
            disabled={disabled}
            onChange={onChange}
            initial={open.id}
          />
        </Dialog>
      ) : null}
    </Box>
  );
}

export default CustomUiEditor;
