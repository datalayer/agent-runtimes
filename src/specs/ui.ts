/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * UI Catalog.
 *
 * The UI plugins: the Reactor plugins an interface is made of (R8).
 *
 * This file is AUTO-GENERATED from YAML specifications.
 * DO NOT EDIT MANUALLY - run 'make specs' to regenerate.
 */

import type { ComponentSpec, UISpec } from '../types/agentspecs';

export const A2UI_SURFACE_UI_0_0_1: UISpec = {
  id: 'a2ui-surface',
  version: '0.0.1',
  name: 'Surfaces in the conversation',
  description:
    'Forms, tables and cards the agent draws in the conversation; what you fill in goes back to it.',
  emoji: '🪟',
  octicon: 'browser',
  plugin: '@datalayer/agent-plugin-a2ui-surface',
  folder: 'a2ui-surface',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/a2ui-surface',
    export: 'A2uiSurfacePlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: 'a2ui/v0.9',
  components: [
    {
      id: 'Text',
      name: 'Text',
      category: 'text',
      emoji: '🔤',
      description:
        'Words on the page: a heading, a paragraph, the answer — plain or Markdown.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['text'],
        properties: {
          text: {
            type: 'string',
            title: 'Words',
            description: 'What it says, plain or in simple Markdown.',
          },
          variant: {
            type: 'string',
            title: 'Style',
            description: 'A heading of a level, a caption, or body text.',
            enum: ['h1', 'h2', 'h3', 'h4', 'h5', 'caption', 'body'],
            default: 'body',
          },
        },
      },
      events: [],
    },
    {
      id: 'Image',
      name: 'Image',
      category: 'media',
      emoji: '🖼️',
      description: 'A picture: a chart rendered elsewhere, a logo, a photo.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['url'],
        properties: {
          url: {
            type: 'string',
            title: 'Address',
            description: 'Where the picture is.',
          },
          description: {
            type: 'string',
            title: 'Description',
            description: 'What it shows, for those who cannot see it.',
          },
          fit: {
            type: 'string',
            title: 'Fit',
            description: 'How it is resized to its place.',
            enum: ['contain', 'cover', 'fill', 'none', 'scaleDown'],
            default: 'fill',
          },
          variant: {
            type: 'string',
            title: 'Size',
            description: 'An icon, an avatar, a feature or a header.',
            enum: [
              'icon',
              'avatar',
              'smallFeature',
              'mediumFeature',
              'largeFeature',
              'header',
            ],
            default: 'mediumFeature',
          },
        },
      },
      events: [],
    },
    {
      id: 'Icon',
      name: 'Icon',
      category: 'media',
      emoji: '🔣',
      description:
        'A small drawing that says what something is: a check, a warning, a link.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['name'],
        properties: {
          name: {
            type: 'string',
            title: 'Icon',
            description: 'Which drawing, by its name.',
            enum: [
              'accountCircle',
              'add',
              'arrowBack',
              'arrowForward',
              'attachFile',
              'calendarToday',
              'call',
              'camera',
              'check',
              'close',
              'delete',
              'download',
              'edit',
              'event',
              'error',
              'fastForward',
              'favorite',
              'favoriteOff',
              'folder',
              'help',
              'home',
              'info',
              'locationOn',
              'lock',
              'lockOpen',
              'mail',
              'menu',
              'moreVert',
              'moreHoriz',
              'notificationsOff',
              'notifications',
              'pause',
              'payment',
              'person',
              'phone',
              'photo',
              'play',
              'print',
              'refresh',
              'rewind',
              'search',
              'send',
              'settings',
              'share',
              'shoppingCart',
              'skipNext',
              'skipPrevious',
              'star',
              'starHalf',
              'starOff',
              'stop',
              'upload',
              'visibility',
              'visibilityOff',
              'volumeDown',
              'volumeMute',
              'volumeOff',
              'volumeUp',
              'warning',
            ],
          },
        },
      },
      events: [],
    },
    {
      id: 'Video',
      name: 'Video',
      category: 'media',
      emoji: '🎬',
      description: 'A film played in place.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['url'],
        properties: {
          url: {
            type: 'string',
            title: 'Address',
            description: 'Where the film is.',
          },
        },
      },
      events: [],
    },
    {
      id: 'AudioPlayer',
      name: 'Audio',
      category: 'media',
      emoji: '🔊',
      description:
        'A sound played in place: a recording, a summary read aloud.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['url'],
        properties: {
          url: {
            type: 'string',
            title: 'Address',
            description: 'Where the sound is.',
          },
          description: {
            type: 'string',
            title: 'Description',
            description: 'What it is: a title or a summary.',
          },
        },
      },
      events: [],
    },
    {
      id: 'Row',
      name: 'Row',
      category: 'layout',
      emoji: '➡️',
      description: 'Children side by side, left to right.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['children'],
        properties: {
          children: {
            type: 'array',
            title: 'Blocks',
            description: 'The blocks inside it, by id, left to right.',
            items: {
              type: 'string',
            },
          },
          justify: {
            type: 'string',
            title: 'Spacing',
            description: 'How the blocks share the width.',
            enum: [
              'center',
              'end',
              'spaceAround',
              'spaceBetween',
              'spaceEvenly',
              'start',
              'stretch',
            ],
            default: 'start',
          },
          align: {
            type: 'string',
            title: 'Alignment',
            description: 'How the blocks line up top to bottom.',
            enum: ['start', 'center', 'end', 'stretch'],
            default: 'stretch',
          },
        },
      },
      events: [],
    },
    {
      id: 'Column',
      name: 'Column',
      category: 'layout',
      emoji: '⬇️',
      description: 'Children one under the other.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['children'],
        properties: {
          children: {
            type: 'array',
            title: 'Blocks',
            description: 'The blocks inside it, by id, top to bottom.',
            items: {
              type: 'string',
            },
          },
          justify: {
            type: 'string',
            title: 'Spacing',
            description: 'How the blocks share the height.',
            enum: [
              'start',
              'center',
              'end',
              'spaceBetween',
              'spaceAround',
              'spaceEvenly',
              'stretch',
            ],
            default: 'start',
          },
          align: {
            type: 'string',
            title: 'Alignment',
            description: 'How the blocks line up left to right.',
            enum: ['center', 'end', 'start', 'stretch'],
            default: 'stretch',
          },
        },
      },
      events: [],
    },
    {
      id: 'List',
      name: 'List',
      category: 'layout',
      emoji: '📃',
      description:
        'Items one after the other, each drawn by the same children: results, alternatives, steps.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['children'],
        properties: {
          children: {
            type: 'array',
            title: 'Blocks',
            description:
              'The blocks inside it, by id, or the template repeated over a list.',
            items: {
              type: 'string',
            },
          },
          direction: {
            type: 'string',
            title: 'Direction',
            description: 'One under the other, or side by side.',
            enum: ['vertical', 'horizontal'],
            default: 'vertical',
          },
          align: {
            type: 'string',
            title: 'Alignment',
            description: 'How the items line up across.',
            enum: ['start', 'center', 'end', 'stretch'],
            default: 'stretch',
          },
        },
      },
      events: [],
    },
    {
      id: 'Card',
      name: 'Card',
      category: 'layout',
      emoji: '🗂️',
      description: 'A framed group: what belongs together, set apart.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['child'],
        properties: {
          child: {
            type: 'string',
            title: 'Block',
            description:
              'The one block inside it, by id; a Row or Column for several.',
          },
        },
      },
      events: [],
    },
    {
      id: 'Tabs',
      name: 'Tabs',
      category: 'layout',
      emoji: '📑',
      description: 'Several views of one place, one shown at a time.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['tabs'],
        properties: {
          tabs: {
            type: 'array',
            title: 'Tabs',
            description: "Each tab's title and the block it shows, by id.",
            minItems: 1,
            items: {
              type: 'object',
              required: ['title', 'child'],
              properties: {
                title: {
                  type: 'string',
                },
                child: {
                  type: 'string',
                },
              },
            },
          },
        },
      },
      events: [],
    },
    {
      id: 'Divider',
      name: 'Divider',
      category: 'layout',
      emoji: '➖',
      description: 'A line between what comes before and after.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        properties: {
          axis: {
            type: 'string',
            title: 'Direction',
            description: 'Across or up and down.',
            enum: ['horizontal', 'vertical'],
            default: 'horizontal',
          },
        },
      },
      events: [],
    },
    {
      id: 'Modal',
      name: 'Modal',
      category: 'layout',
      emoji: '🪟',
      description:
        'A window over the page, opened by a trigger: details, a confirmation.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['trigger', 'content'],
        properties: {
          trigger: {
            type: 'string',
            title: 'Opened by',
            description: 'The block that opens it, by id: a button.',
          },
          content: {
            type: 'string',
            title: 'Shows',
            description: 'The block shown inside it, by id.',
          },
        },
      },
      events: [],
    },
    {
      id: 'Button',
      name: 'Button',
      category: 'action',
      emoji: '🔘',
      description:
        'An action the person takes: send, run, approve. One filled button per screen.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['child', 'action'],
        properties: {
          child: {
            type: 'string',
            title: 'Label',
            description: 'The block on it, by id: a Text for its words.',
          },
          variant: {
            type: 'string',
            title: 'Style',
            description:
              'Primary for the one main action, borderless for a link.',
            enum: ['default', 'primary', 'borderless'],
            default: 'default',
          },
          action: {
            type: 'object',
            title: 'Does',
            description: 'What pressing it sends, by name, with what it reads.',
          },
        },
      },
      events: [],
    },
    {
      id: 'TextField',
      name: 'Input',
      category: 'input',
      emoji: '⌨️',
      description:
        'A field the person types in: a word, a sentence, a number, a date.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['label'],
        properties: {
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads beside it.',
          },
          value: {
            type: 'string',
            title: 'Value',
            description: 'What is typed in it.',
          },
          variant: {
            type: 'string',
            title: 'Kind',
            description: 'A short or long text, a number, or hidden as typed.',
            enum: ['longText', 'number', 'shortText', 'obscured'],
            default: 'shortText',
          },
          validationRegexp: {
            type: 'string',
            title: 'Pattern',
            description: 'A regular expression what is typed must match.',
          },
        },
      },
      events: [],
    },
    {
      id: 'CheckBox',
      name: 'Checkbox',
      category: 'input',
      emoji: '☑️',
      description: 'Yes or no: an option on or off, a consent given.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['label', 'value'],
        properties: {
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads beside it.',
          },
          value: {
            type: 'boolean',
            title: 'Value',
            description: 'Whether it is ticked.',
          },
        },
      },
      events: [],
    },
    {
      id: 'ChoicePicker',
      name: 'Select',
      category: 'input',
      emoji: '🔽',
      description:
        'One choice, or several, among options the builder lists or the data gives.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['options', 'value'],
        properties: {
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads above the options.',
          },
          variant: {
            type: 'string',
            title: 'Choice',
            description: 'One of the options, or several.',
            enum: ['multipleSelection', 'mutuallyExclusive'],
            default: 'mutuallyExclusive',
          },
          options: {
            type: 'array',
            title: 'Options',
            description:
              'What may be chosen: the words read and the value sent.',
            items: {
              type: 'object',
              required: ['label', 'value'],
              properties: {
                label: {
                  type: 'string',
                },
                value: {
                  type: 'string',
                },
              },
            },
          },
          value: {
            type: 'array',
            title: 'Value',
            description: 'The values chosen.',
            items: {
              type: 'string',
            },
          },
          displayStyle: {
            type: 'string',
            title: 'Shown as',
            description: 'Checkboxes or chips.',
            enum: ['checkbox', 'chips'],
            default: 'checkbox',
          },
          filterable: {
            type: 'boolean',
            title: 'Searchable',
            description: 'A search field above the options.',
            default: false,
          },
        },
      },
      events: [],
    },
    {
      id: 'Slider',
      name: 'Slider',
      category: 'input',
      emoji: '🎚️',
      description:
        'A number chosen along a range: a weight, a budget, a threshold.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['value', 'max'],
        properties: {
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads beside it.',
          },
          min: {
            type: 'number',
            title: 'Least',
            description: 'The smallest value.',
            default: 0,
          },
          max: {
            type: 'number',
            title: 'Most',
            description: 'The largest value.',
          },
          value: {
            type: 'number',
            title: 'Value',
            description: 'The value chosen.',
          },
        },
      },
      events: [],
    },
    {
      id: 'DateTimeInput',
      name: 'Date and time',
      category: 'input',
      emoji: '📅',
      description: 'A date, a time, or both, chosen from a calendar.',
      version: '0.9.0',
      standard: true,
      properties: {
        type: 'object',
        required: ['value'],
        properties: {
          value: {
            type: 'string',
            title: 'Value',
            description: 'The date or time chosen, in ISO 8601.',
          },
          enableDate: {
            type: 'boolean',
            title: 'Date',
            description: 'A date may be chosen.',
            default: false,
          },
          enableTime: {
            type: 'boolean',
            title: 'Time',
            description: 'A time may be chosen.',
            default: false,
          },
          min: {
            type: 'string',
            title: 'Earliest',
            description: 'The earliest that may be chosen, in ISO 8601.',
          },
          max: {
            type: 'string',
            title: 'Latest',
            description: 'The latest that may be chosen, in ISO 8601.',
          },
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads beside it.',
          },
        },
      },
      events: [],
    },
    {
      id: 'Table',
      name: 'Table',
      category: 'data',
      emoji: '📋',
      description:
        'Rows the agent found or keeps, with the columns the builder chooses.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        required: ['columns'],
        properties: {
          title: {
            type: 'string',
            title: 'Title',
            description: 'What the table is, above it.',
          },
          columns: {
            type: 'array',
            title: 'Columns',
            description: 'The columns, in order.',
            minItems: 1,
            items: {
              type: 'string',
            },
          },
          page_size: {
            type: 'integer',
            title: 'Rows per page',
            description: 'How many rows show at once.',
            minimum: 1,
            maximum: 500,
            default: 20,
          },
          selectable: {
            type: 'boolean',
            title: 'Selectable',
            description: 'A row may be chosen, and its choice sent.',
            default: false,
          },
        },
      },
      bindings: {
        shows: ['rows'],
        sends: ['selected'],
      },
      events: ['select'],
      example: {
        title: 'Runs',
        columns: ['model', 'pass rate', 'cost'],
      },
    },
    {
      id: 'Chart',
      name: 'Chart',
      category: 'data',
      emoji: '📊',
      description:
        'Numbers drawn: a bar, a line, a scatter of what the agent measured.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        required: ['kind', 'x', 'y'],
        properties: {
          title: {
            type: 'string',
            title: 'Title',
            description: 'What the chart shows, above it.',
          },
          kind: {
            type: 'string',
            title: 'Kind',
            description: 'How the numbers are drawn.',
            enum: ['bar', 'line', 'scatter', 'area'],
            default: 'bar',
          },
          x: {
            type: 'string',
            title: 'Across',
            description: 'The field along the bottom.',
          },
          y: {
            type: 'string',
            title: 'Up',
            description: 'The field measured.',
          },
          series: {
            type: 'string',
            title: 'Series',
            description: 'A field whose values are drawn apart.',
          },
        },
      },
      bindings: {
        shows: ['points'],
        sends: [],
      },
      events: [],
      example: {
        kind: 'bar',
        x: 'model',
        y: 'pass rate',
      },
    },
    {
      id: 'FileUpload',
      name: 'File upload',
      category: 'input',
      emoji: '📎',
      description:
        'A file the person gives the agent: a document to read, a sheet to check.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        required: ['label'],
        properties: {
          label: {
            type: 'string',
            title: 'Label',
            description: 'What the person reads beside it.',
          },
          accept: {
            type: 'array',
            title: 'Accepts',
            description: 'The kinds of file it takes, by extension.',
            items: {
              type: 'string',
              pattern: '^\\.[a-z0-9]+$',
            },
          },
          multiple: {
            type: 'boolean',
            title: 'Several',
            description: 'More than one file at once.',
            default: false,
          },
          max_mb: {
            type: 'integer',
            title: 'Largest (MB)',
            description: 'The largest file it takes.',
            minimum: 1,
            maximum: 500,
            default: 25,
          },
        },
      },
      bindings: {
        shows: [],
        sends: ['files'],
      },
      events: ['upload'],
      example: {
        label: 'The contract',
        accept: ['.pdf', '.docx'],
      },
    },
    {
      id: 'Chat',
      name: 'Chat',
      category: 'conversation',
      emoji: '💬',
      description:
        'The conversation with the agent: its welcome, its starters, the composer.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        properties: {
          welcome: {
            type: 'string',
            title: 'Welcome',
            description: 'What it says before anyone writes.',
          },
          placeholder: {
            type: 'string',
            title: 'Composer hint',
            description: 'Shown in the composer while it is empty.',
            default: 'Ask anything',
          },
          starters: {
            type: 'array',
            title: 'Starters',
            description: 'Questions offered before the first message.',
            maxItems: 6,
            items: {
              type: 'string',
            },
          },
          show_tools: {
            type: 'boolean',
            title: 'Shows its tools',
            description: 'The tool calls are shown as they happen.',
            default: true,
          },
        },
      },
      bindings: {
        shows: ['messages'],
        sends: ['message'],
      },
      events: ['send'],
      example: {
        welcome: 'Ask me to research anything.',
        starters: ['What changed in Python 3.13?'],
      },
    },
    {
      id: 'Evidence',
      name: 'Evidence',
      category: 'data',
      emoji: '🔎',
      description:
        'What an answer rests on: the sources opened, the passages cited, each with its link.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        properties: {
          title: {
            type: 'string',
            title: 'Title',
            description: 'Above the sources.',
            default: 'Sources',
          },
          show_passages: {
            type: 'boolean',
            title: 'Shows passages',
            description: 'Each source with the passage cited from it.',
            default: true,
          },
          max_items: {
            type: 'integer',
            title: 'Most shown',
            description: 'How many sources show before *more*.',
            minimum: 1,
            maximum: 50,
            default: 5,
          },
        },
      },
      bindings: {
        shows: ['sources'],
        sends: [],
      },
      events: ['open'],
      example: {
        title: 'What this rests on',
      },
    },
    {
      id: 'Form',
      name: 'Form',
      category: 'input',
      emoji: '🧾',
      description:
        'Several fields asked at once, from a JSON Schema, checked as they are filled and again when they arrive (drawn with @datalayer/primer-rjsf).',
      version: '1.1.0',
      standard: false,
      properties: {
        type: 'object',
        required: ['schema'],
        properties: {
          title: {
            type: 'string',
            title: 'Title',
            description: 'What the form is for, above it.',
          },
          schema: {
            type: 'object',
            title: 'Fields',
            description:
              'The JSON Schema of what is asked: its fields, their types, what is required.',
          },
          ui: {
            type: 'object',
            title: 'How its fields are drawn',
            description:
              "By field name, the ui: options @datalayer/primer-rjsf reads (a uiSchema): ui:widget one of select, radio, range, updown, switch, checkbox, text, textarea, date, checkboxes, tags; each field's own widget when unsaid.",
          },
          submit_label: {
            type: 'string',
            title: 'Send button',
            description: 'The words on its button.',
            default: 'Send',
          },
        },
      },
      bindings: {
        shows: ['values'],
        sends: ['values'],
      },
      events: ['submit'],
      example: {
        title: 'The quote',
        schema: {
          type: 'object',
          required: ['seats'],
          properties: {
            seats: {
              type: 'integer',
              minimum: 1,
              title: 'Seats',
            },
          },
        },
      },
    },
    {
      id: 'Download',
      name: 'File to download',
      category: 'data',
      emoji: '📄',
      description:
        'A file the agent gives, to save: a report, a sheet, an export — by its link, or the file itself as a data: URL.',
      version: '1.0.0',
      standard: false,
      properties: {
        type: 'object',
        required: ['name', 'url'],
        properties: {
          name: {
            type: 'string',
            title: 'File name',
            description: 'What the file is saved as, with its extension.',
            minLength: 1,
          },
          url: {
            type: 'string',
            title: 'Link',
            description:
              'Where the file is: an http(s) link, or the file itself as a data: URL.',
            pattern: '^(https?://|data:)',
          },
          media_type: {
            type: 'string',
            title: 'Kind',
            description:
              'Its media type (text/csv, application/pdf…), said beside its name.',
          },
          size: {
            type: 'integer',
            title: 'Size (bytes)',
            description: 'How large it is, said beside its name.',
            minimum: 0,
          },
          description: {
            type: 'string',
            title: 'Description',
            description: 'A line under its name.',
          },
        },
      },
      bindings: {
        shows: [],
        sends: [],
      },
      events: ['download'],
      example: {
        name: 'totals.csv',
        url: 'data:text/csv;base64,bW9udGgsdG90YWwKSmFuLDEyMDAK',
        media_type: 'text/csv',
        size: 21,
        description: "The month's totals.",
      },
    },
  ],
};

export const A2UI_VIEW_UI_0_0_1: UISpec = {
  id: 'a2ui-view',
  version: '0.0.1',
  name: 'Surface view',
  description:
    'The last result of the code, shown as a page you can use rather than as raw output.',
  emoji: '🖼',
  octicon: 'browser',
  plugin: '@datalayer/agent-plugin-a2ui',
  folder: 'a2ui',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/a2ui',
    export: 'A2uiPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.command', 'agent.viewType'],
    commands: ['a2ui'],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: [],
  catalog: '',
  components: [],
};

export const ACCOUNTING_ACTIONS_UI_0_0_1: UISpec = {
  id: 'accounting-actions',
  version: '0.0.1',
  name: 'Accounting actions',
  description:
    'Buttons for the accounting requests made every day (unpaid bills, overdue bills, drafts to approve, unpaid customer invoices, this month, the company): choices on the empty conversation, then one line over the composer. Each sends its request as your turn; the plugin calls no tool. In French and English.',
  emoji: '🔘',
  octicon: 'checklist',
  plugin: '@datalayer/agent-plugin-accounting-actions',
  folder: 'accounting-actions',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/accounting-actions',
    export: 'accountingActionsPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.suggestion', 'agent.prompt.panel'],
    commands: [],
  },
  contributionPoints: [],
  settings: {
    type: 'object',
    properties: {
      language: {
        type: 'string',
        title: 'Language',
        description:
          'The language of the buttons and of their requests, fr or en; empty, the language the chat speaks.',
        enum: ['', 'en', 'fr'],
        default: '',
      },
      actions: {
        type: 'array',
        title: 'Buttons',
        description:
          "The buttons, in order, in place of the plugin's own; empty, its own. One that names the id of one of its own (unpaid-bills, overdue-bills, drafts, unpaid-customer-invoices, this-month, company) changes only what it says; a new one has a label and a prompt.",
        default: [],
        items: {
          type: 'object',
          properties: {
            id: {
              type: 'string',
              title: 'Id',
              description:
                "One of the plugin's own, to keep or change it, or a new one's.",
            },
            label: {
              type: 'string',
              title: 'Label',
              description: 'Its words on the button.',
            },
            description: {
              type: 'string',
              title: 'Description',
              description:
                'What it shows, in a line, on the empty conversation.',
            },
            prompt: {
              type: 'string',
              title: 'Request',
              description:
                "What is sent as the person's turn; {today}, {month_start} and {month_end} are filled with their dates.",
            },
            icon: {
              type: 'string',
              title: 'Icon',
              description: 'Its octicon.',
              enum: [
                'alert',
                'calendar',
                'checklist',
                'clock',
                'credit-card',
                'file',
                'organization',
                'people',
                'question',
                'search',
              ],
            },
            group: {
              type: 'string',
              title: 'Group',
              description:
                'The heading it stands under on the empty conversation; the line over the composer is divided between groups.',
            },
          },
        },
      },
    },
  },
  renderers: [],
  placements: ['footer'],
  catalog: '',
  components: [],
};

export const AGENTSPECS_UI_0_0_1: UISpec = {
  id: 'agentspecs',
  version: '0.0.1',
  name: 'Agent picker',
  description: 'Choose which agent answers in this conversation.',
  emoji: '🤖',
  octicon: 'people',
  plugin: '@datalayer/agent-plugin-agentspecs',
  folder: 'agentspecs',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/agentspecs',
    export: 'AgentspecsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.header'],
    points: ['agent.command'],
    commands: ['agents'],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const ANALYSIS_HEADER_UI_0_0_1: UISpec = {
  id: 'analysis-header',
  version: '0.0.1',
  name: 'Analysis header',
  description:
    "The Functional Analyst's title bar: what is being analysed, whether its diagrams parse, and a button that asks for it on the canvas.",
  emoji: '📐',
  octicon: 'workflow',
  plugin: '@datalayer/agent-plugin-analysis-header',
  folder: 'analysis-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/analysis-header',
    export: 'analysisHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_analysis_header',
    when: 'Call it once you know what is being analysed (a few words as the label of subject), and after each diagram you write to say whether the diagrams parse. Never show a diagram as valid that Mermaid refused.',
    items: [
      {
        id: 'subject',
        kind: 'indicator',
        display: 'label',
        label: 'Subject',
        description: 'What is being analysed, such as "Checkout flow".',
        octicon: 'workflow',
      },
      {
        id: 'check',
        kind: 'indicator',
        display: 'status',
        label: 'Diagrams',
        description:
          'Whether the diagrams parse, said from what Mermaid answered, such as "2 diagrams valid" (tone "success") or "Diagram refused" (tone "danger").',
        octicon: 'check-circle',
      },
      {
        id: 'canvas',
        kind: 'action',
        label: 'Draw on the canvas',
        description:
          'Asks for the subject as a drawing on the Excalidraw canvas.',
        octicon: 'paintbrush',
        message:
          'Draw this on the canvas, each part a labelled shape and the arrows bound to them.',
      },
    ],
  },
  catalog: '',
  components: [],
};

export const APP_ACTIVITY_UI_0_0_1: UISpec = {
  id: 'app-activity',
  version: '0.0.1',
  name: 'Activity',
  description:
    'What your agent did, is doing, and is about to do, beside its page.',
  emoji: '🕘',
  octicon: 'pulse',
  plugin: '@datalayer/agent-plugin-app-activity',
  folder: 'app-activity',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-activity',
    export: 'defineAgentActivityPlugin',
    kind: 'factory',
  },
  per: 'agent',
  contributions: {
    slots: ['agent.sidebar'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const APP_COMPONENTS_UI_0_0_1: UISpec = {
  id: 'app-components',
  version: '0.0.1',
  name: 'Your own components',
  description:
    "The components your agent's developer wrote, on its page and in its answers.",
  emoji: '🧩',
  octicon: 'apps',
  plugin: '@datalayer/agent-plugin-app-components',
  folder: 'app-components',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-components',
    export: 'defineAgentComponentsPlugin',
    kind: 'factory',
  },
  per: 'agent',
  contributions: {
    slots: [],
    points: ['agent.a2ui.component', 'agent.canvas.block'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: [],
  catalog: '',
  components: [],
};

export const APP_COMPUTER_UI_0_0_1: UISpec = {
  id: 'app-computer',
  version: '0.0.1',
  name: 'Computer',
  description:
    'The computer your agent works on: what ran there, its files, and taking it over.',
  emoji: '🖥️',
  octicon: 'device-desktop',
  plugin: '@datalayer/agent-plugin-app-computer',
  folder: 'app-computer',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-computer',
    export: 'defineAgentComputerPlugin',
    kind: 'factory',
  },
  per: 'agent',
  contributions: {
    slots: ['agent.sidebar'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const APP_ELEMENTS_UI_0_0_1: UISpec = {
  id: 'app-elements',
  version: '0.0.1',
  name: 'Side panel and pages',
  description:
    'What your agent opens beside the conversation: a side panel, a page of its own, a question for you.',
  emoji: '🗂️',
  octicon: 'sidebar-expand',
  plugin: '@datalayer/agent-plugin-app-elements',
  folder: 'app-elements',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-elements',
    export: 'AgentElementsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['root'],
    points: ['reactor.ui.renderer'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: [],
  catalog: '',
  components: [],
};

export const APP_PAGE_UI_0_0_1: UISpec = {
  id: 'app-page',
  version: '0.0.1',
  name: 'Agent page',
  description: "Your agent's page, drawn beside its conversation.",
  emoji: '📈',
  octicon: 'browser',
  plugin: '@datalayer/agent-plugin-app-page',
  folder: 'app-page',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-page',
    export: 'defineAgentPagePlugin',
    kind: 'factory',
  },
  per: 'agent',
  contributions: {
    slots: [],
    points: ['agent.chat.surface'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui', 'mcp-apps'],
  placements: [],
  catalog: '',
  components: [],
};

export const APP_RULES_UI_0_0_1: UISpec = {
  id: 'app-rules',
  version: '0.0.1',
  name: 'Rules and approvals',
  description:
    'When your agent acts alone, when it asks you, and the approvals waiting for your yes.',
  emoji: '🛡️',
  octicon: 'shield-check',
  plugin: '@datalayer/agent-plugin-app-rules',
  folder: 'app-rules',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/app-rules',
    export: 'defineAgentRulesPlugin',
    kind: 'factory',
  },
  per: 'agent',
  contributions: {
    slots: ['agent.sidebar'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const AWS_HEADER_UI_0_0_1: UISpec = {
  id: 'aws-header',
  version: '0.0.1',
  name: 'AWS header',
  description:
    "The Steward's title bar: the monthly savings it found, a drop-down for the region it looks at, and how much of the compute Savings Plans cover.",
  emoji: '💸',
  octicon: 'graph',
  plugin: '@datalayer/agent-plugin-aws-header',
  folder: 'aws-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/aws-header',
    export: 'awsHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_aws_header',
    when: 'Call it once you have read them: the savings found so far (the number of recommendations as the value, their estimated monthly sum as the label, such as "$2,701/month"), and the Savings Plans coverage of compute in percent. Nothing is changed in the account.',
    items: [
      {
        id: 'savings',
        kind: 'indicator',
        display: 'counter',
        label: 'Savings found',
        description:
          'The recommendations found in this session (the value) and their estimated monthly sum (the label). Estimates only, nothing is changed in the account.',
        octicon: 'graph',
      },
      {
        id: 'region',
        kind: 'choice',
        label: 'Region',
        description: 'The AWS region the readings are narrowed to.',
        octicon: 'globe',
        default: 'all',
        says: "Chosen in the chat's header: look at the region {label} only, and say so in the answer.",
        options: [
          {
            id: 'all',
            label: 'All regions',
            says: '',
          },
          {
            id: 'us-east-1',
            label: 'us-east-1',
          },
          {
            id: 'us-west-2',
            label: 'us-west-2',
          },
          {
            id: 'eu-west-1',
            label: 'eu-west-1',
          },
          {
            id: 'eu-central-1',
            label: 'eu-central-1',
          },
        ],
      },
      {
        id: 'coverage',
        kind: 'indicator',
        display: 'meter',
        unit: '%',
        max: 100,
        label: 'Savings Plans coverage',
        description:
          'How much of the compute spend Savings Plans cover, in percent, as Cost Explorer says it. Tone "attention" under 50, "success" from 70.',
        octicon: 'meter',
      },
    ],
  },
  supersedes: ['aws-savings-badge'],
  catalog: '',
  components: [],
};

export const AWS_SAVINGS_BADGE_UI_0_0_1: UISpec = {
  id: 'aws-savings-badge',
  version: '0.0.1',
  name: 'Savings found',
  description:
    "This session's estimated monthly savings and the AWS account they were found in, in the chat's title bar, read from the recommendations recorded (record_recommendation, list_recommendations).",
  emoji: '💸',
  octicon: 'graph',
  plugin: '@datalayer/agent-plugin-aws-savings-badge',
  folder: 'aws-savings-badge',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/aws-savings-badge',
    export: 'awsSavingsBadgePlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const AWS_SAVINGS_UI_0_0_1: UISpec = {
  id: 'aws-savings',
  version: '0.0.1',
  name: 'AWS savings',
  description:
    'The recommended savings, largest first, each with its evidence, its state and its estimated monthly saving, and their sum (list_recommendations).',
  emoji: '💸',
  octicon: 'list-ordered',
  plugin: '@datalayer/agent-plugin-aws-savings',
  folder: 'aws-savings',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/aws-savings',
    export: 'AwsSavingsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const BANK_RECONCILIATION_UI_0_0_1: UISpec = {
  id: 'bank-reconciliation',
  version: '0.0.1',
  name: 'Bank reconciliation',
  description:
    'Bank lines beside the invoices they would settle, with the difference and how sure the agent is; you tick the matches you approve and send them back (show_reconciliation).',
  emoji: '🧾',
  octicon: 'git-compare',
  plugin: '@datalayer/agent-plugin-bank-reconciliation',
  folder: 'bank-reconciliation',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/bank-reconciliation',
    export: 'BankReconciliationPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const BASKET_TOTAL_UI_0_0_1: UISpec = {
  id: 'basket-total',
  version: '0.0.1',
  name: 'Basket total',
  description:
    "The basket the agent is putting together, in the chat's title bar: how many items and its total, read from the last basket it showed (show_basket).",
  emoji: '🛒',
  octicon: 'package',
  plugin: '@datalayer/agent-plugin-basket-total',
  folder: 'basket-total',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/basket-total',
    export: 'basketTotalPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const BELGIAN_FEDERAL_UI_0_0_1: UISpec = {
  id: 'belgian-federal',
  version: '0.0.1',
  name: 'Belgian federal services',
  description:
    "Your organizations with their Belgian enterprise number, a picker that proposes the one with a valid number, and what the Belgian tools do by task; the company chosen in the chat's title bar.",
  emoji: '🇧🇪',
  octicon: 'organization',
  plugin: '@datalayer/agent-plugin-belgian-federal',
  folder: 'belgian-federal',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/belgian-federal',
    export: 'BelgianFederalPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const BLUESKY_POST_PREVIEW_UI_0_0_1: UISpec = {
  id: 'bluesky-post-preview',
  version: '0.0.1',
  name: 'Bluesky post preview',
  description:
    'A post or reply on Bluesky as it will stand there, with its length against the 300 characters Bluesky takes and its images, above its approval (post_to_bluesky, reply_on_bluesky).',
  emoji: '🦋',
  octicon: 'megaphone',
  plugin: '@datalayer/agent-plugin-bluesky-post-preview',
  folder: 'bluesky-post-preview',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/bluesky-post-preview',
    export: 'BlueskyPostPreviewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const BOOKS_HEADER_UI_0_0_1: UISpec = {
  id: 'books-header',
  version: '0.0.1',
  name: 'Books header',
  description:
    "The Accountant's title bar: a drop-down for the period it reads, how many payments are still to match, and the invoices still open.",
  emoji: '🧮',
  octicon: 'book',
  plugin: '@datalayer/agent-plugin-books-header',
  folder: 'books-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/books-header',
    export: 'booksHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_books_header',
    when: 'Call it each time you have counted them in the books: the payments not matched yet, and the open invoices with their total due as the label. Every figure comes from the books.',
    items: [
      {
        id: 'period',
        kind: 'choice',
        label: 'Period',
        description: 'The accounting period the answers are about.',
        octicon: 'calendar',
        default: 'last-month',
        says: "Chosen in the chat's header: the period to read is {label}, counted from today's date in the books, unless the person names another.",
        options: [
          {
            id: 'last-month',
            label: 'Last month',
          },
          {
            id: 'this-month',
            label: 'This month',
          },
          {
            id: 'this-quarter',
            label: 'This quarter',
          },
          {
            id: 'year-to-date',
            label: 'Year to date',
          },
        ],
      },
      {
        id: 'unmatched',
        kind: 'indicator',
        display: 'counter',
        label: 'Payments to match',
        description:
          'How many payments received are not matched to an invoice yet. Tone "attention" while some remain, "success" at none.',
        octicon: 'git-compare',
      },
      {
        id: 'open_invoices',
        kind: 'indicator',
        display: 'counter',
        label: 'Open invoices',
        description:
          'How many customer invoices are still open; the label carries the total due, such as "open · 14,585.50 EUR".',
        octicon: 'file',
      },
    ],
  },
  catalog: '',
  components: [],
};

export const BROWSER_SESSION_UI_0_0_1: UISpec = {
  id: 'browser-session',
  version: '0.0.1',
  name: 'Browser sessions',
  description:
    "Sign in to LinkedIn in your runtime's own browser, from the chat, so that its MCP server reads and acts through your session.",
  emoji: '🌐',
  octicon: 'browser',
  plugin: '@datalayer/agent-plugin-browser-session',
  folder: 'browser-session',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/browser-session',
    export: 'BrowserSessionPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header'],
  catalog: '',
  components: [],
};

export const CANVAS_BLOCKS_UI_0_0_1: UISpec = {
  id: 'canvas-blocks',
  version: '0.0.1',
  name: 'Blocks',
  description:
    "The blocks you place on your agent's page in the visual editor, one set for each part that draws them.",
  emoji: '🧱',
  octicon: 'apps',
  plugin: '@datalayer/agent-plugin-ui',
  folder: 'canvas-blocks',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/canvas-blocks',
    export: 'CANVAS_BLOCK_PLUGINS',
    kind: 'plugins',
  },
  per: 'ui',
  contributions: {
    slots: [],
    points: ['agent.canvas.block'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const CANVAS_PARTS_UI_0_0_1: UISpec = {
  id: 'canvas-parts',
  version: '0.0.1',
  name: 'Parts',
  description:
    'What you drop on your agent in the visual editor: connections, skills, models, rules, tests and events.',
  emoji: '🧰',
  octicon: 'package',
  plugin: '@datalayer/agent-plugin-parts',
  folder: 'canvas-parts',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/canvas-parts',
    export: 'CANVAS_PART_PLUGINS',
    kind: 'plugins',
  },
  per: 'source',
  contributions: {
    slots: [],
    points: ['agent.canvas.part'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const CHAT_EXTRAS_UI_0_0_1: UISpec = {
  id: 'chat-extras',
  version: '0.0.1',
  name: 'Banner and status',
  description:
    'A live banner over the conversation and a status line under it, set by the page around it.',
  emoji: '📣',
  octicon: 'megaphone',
  plugin: '@datalayer/agent-plugin-chat-extras',
  folder: 'chat-extras',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/chat-extras',
    export: 'createChatExtrasPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.extras'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const CHAT_HEADER_UI_0_0_1: UISpec = {
  id: 'chat-header',
  version: '0.0.1',
  name: 'Chat title bar',
  description:
    "The conversation's title bar: who answers, what it runs on, and its actions.",
  emoji: '🏷️',
  octicon: 'rows',
  plugin: '@datalayer/agent-plugin-chat-header',
  folder: 'chat-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/chat-header',
    export: 'ChatHeaderPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.header'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const CHAT_VIEW_UI_0_0_1: UISpec = {
  id: 'chat-view',
  version: '0.0.1',
  name: 'Chat button',
  description: 'Back to the conversation alone, from under the composer.',
  emoji: '💬',
  octicon: 'comment-discussion',
  plugin: '@datalayer/agent-plugin-chat-view',
  folder: 'chat-view',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/chat-view',
    export: 'ChatViewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const CHAT_UI_0_0_1: UISpec = {
  id: 'chat',
  version: '0.0.1',
  name: 'Chat',
  description:
    'The conversation: what you ask, what it answers, and the work it opens beside it.',
  emoji: '💬',
  octicon: 'comment-discussion',
  plugin: '@datalayer/agent-plugin-chat',
  folder: 'chat',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/chat',
    export: 'ChatPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.turn',
      'agent.command',
      'agent.document.toolbar.item',
      'agent.notebook.toolbar.item',
      'agent.session.action',
      'agent.viewType',
    ],
    commands: ['chat'],
  },
  contributionPoints: [
    'agent.available',
    'agent.chat.composer',
    'agent.chat.extras',
    'agent.chat.header',
    'agent.chat.suggestion',
    'agent.chat.turn',
    'agent.frontendTool',
  ],
  settings: {
    type: 'object',
    properties: {
      placeholder: {
        type: 'string',
        title: 'Composer hint',
        description:
          "Shown in the composer while it is empty; the agent's own when unsaid.",
        default: '',
      },
      defaultSurface: {
        type: 'string',
        title: 'Opens beside it',
        description:
          'What opens beside the conversation: notebook, document, a page, or none.',
        default: 'notebook',
      },
      showSurfaceSelector: {
        type: 'boolean',
        title: 'Offers the switcher',
        description:
          'The strip that switches what is open beside the conversation.',
        default: true,
      },
      hideHeader: {
        type: 'boolean',
        title: 'Hides its title bar',
        description: 'The conversation without its own title bar.',
        default: false,
      },
      headerButtons: {
        type: 'object',
        title: 'Title bar buttons',
        description:
          'Whether the title bar offers a new chat and clearing this one.',
        properties: {
          newChat: {
            type: 'boolean',
            title: 'New chat',
            description: 'Start another conversation.',
          },
          clear: {
            type: 'boolean',
            title: 'Clear',
            description: 'Clear this conversation.',
          },
        },
        default: { newChat: false, clear: false },
      },
      hidePrompt: {
        type: 'boolean',
        title: 'Hides the composer',
        description: 'The conversation read without being written to.',
        default: false,
      },
      promptPlacement: {
        type: 'string',
        title: 'Composer place',
        description: 'Where the composer sits.',
        enum: ['top', 'bottom', 'bottom-chat', 'floating'],
        default: 'bottom',
      },
      autoFocusPrompt: {
        type: 'boolean',
        title: 'Composer takes the caret',
        description: 'The composer is ready to type in when the page opens.',
        default: true,
      },
      suggestionLabels: {
        type: 'boolean',
        title: 'Openers by the composer',
        description:
          'The openers shown as labels by the composer, not only in its menu.',
        default: true,
      },
      emptyState: {
        type: 'object',
        title: 'Before the first message',
        description: 'What the conversation shows before its first message.',
        properties: {
          icon: {
            type: 'boolean',
            title: 'Icon',
            description: "The agent's icon.",
          },
          name: {
            type: 'boolean',
            title: 'Name',
            description: "The agent's name.",
          },
          description: {
            type: 'boolean',
            title: 'Description',
            description: "The agent's description.",
          },
          suggestions: {
            type: 'boolean',
            title: 'Suggestions',
            description: 'What the agent can be asked.',
          },
        },
        default: {
          icon: true,
          name: true,
          description: true,
          suggestions: true,
        },
      },
      fullScreenTopOffset: {
        type: ['number', 'string'],
        title: 'Room kept at the top',
        description:
          "What full screen leaves at the top for the page's own header.",
        default: 0,
      },
    },
  },
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const COMMANDS_UI_0_0_1: UISpec = {
  id: 'commands',
  version: '0.0.1',
  name: 'Command palette',
  description: 'Every command at hand, with Ctrl-K.',
  emoji: '⌘',
  octicon: 'command-palette',
  plugin: '@datalayer/agent-plugin-commands',
  folder: 'commands',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/commands',
    export: 'AgentCommandsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.status'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const COMPOSER_PORTAL_UI_0_0_1: UISpec = {
  id: 'composer-portal',
  version: '0.0.1',
  name: 'Composer',
  description:
    "A button in the chat's toolbar that opens the agent's Composer full screen: its Canvas, its spec and its Python, read only. Every agent's chat has it, listed in its `ui` or not, unless its spec leaves it out (`interface.composer_portal_disabled: true`). Needs no connection: an anonymous visitor has it.",
  emoji: '🧱',
  octicon: 'pencil',
  plugin: '@datalayer/agent-plugin-composer-portal',
  folder: 'composer-portal',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/composer-portal',
    export: 'composerPortalPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['toolbar', 'header'],
  catalog: '',
  components: [],
};

export const DOCUMENT_TOOLBAR_UI_0_0_1: UISpec = {
  id: 'document-toolbar',
  version: '0.0.1',
  name: 'Document toolbar',
  description: "Shows what the document's code blocks run on.",
  emoji: '🔵',
  octicon: 'circle',
  plugin: '@datalayer/agent-plugin-document-toolbar',
  folder: 'document-toolbar',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/document-toolbar',
    export: 'DocumentToolbarPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.document.toolbar'],
    commands: [],
  },
  contributionPoints: ['agent.document.toolbar.item'],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const DOCUMENT_VIEW_UI_0_0_1: UISpec = {
  id: 'document-view',
  version: '0.0.1',
  name: 'Document button',
  description: 'The document beside the conversation, from under the composer.',
  emoji: '📄',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-document-view',
  folder: 'document-view',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/document-view',
    export: 'DocumentViewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const DOCUMENT_UI_0_0_1: UISpec = {
  id: 'document',
  version: '0.0.1',
  name: 'Document',
  description: 'A document beside the conversation, written with the agent.',
  emoji: '📄',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-document',
  folder: 'document',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/document',
    export: 'DocumentPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.surface', 'agent.command'],
    commands: ['document'],
  },
  contributionPoints: ['agent.document.opening', 'agent.document.toolbar'],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const EARTH_AREA_UI_0_0_1: UISpec = {
  id: 'earth-area',
  version: '0.0.1',
  name: 'Area and dates',
  description:
    "The area and the dates Terra searched, in the chat's title bar, read from its last scene search (search_earth_datagranules, show_scenes).",
  emoji: '🗺️',
  octicon: 'location',
  plugin: '@datalayer/agent-plugin-earth-area',
  folder: 'earth-area',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/earth-area',
    export: 'earthAreaPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const EARTH_HEADER_UI_0_0_1: UISpec = {
  id: 'earth-header',
  version: '0.0.1',
  name: 'Earth header',
  description:
    "Terra's title bar: a drop-down for the sensor it searches, and the cloud cover of the scene it is reading.",
  emoji: '🛰️',
  octicon: 'globe',
  plugin: '@datalayer/agent-plugin-earth-header',
  folder: 'earth-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/earth-header',
    export: 'earthHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_earth_header',
    when: 'Call it each time you settle on a scene to read: its cloud cover in percent as the value, and the scene as the label (sensor and date, such as "Sentinel-2 · 8 May").',
    items: [
      {
        id: 'sensor',
        kind: 'choice',
        label: 'Sensor',
        description: 'The satellite sensor the scenes are searched from.',
        octicon: 'broadcast',
        default: 'any',
        says: "Chosen in the chat's header: use {label} scenes only, and say when it holds none for what is asked.",
        options: [
          {
            id: 'any',
            label: 'Any sensor',
            says: '',
          },
          {
            id: 'sentinel-2',
            label: 'Sentinel-2',
          },
          {
            id: 'landsat',
            label: 'Landsat',
          },
        ],
      },
      {
        id: 'cloud',
        kind: 'indicator',
        display: 'meter',
        unit: '%',
        max: 100,
        label: 'Cloud cover',
        description:
          'The cloud cover of the scene being read, in percent; its label names the scene. Tone "success" under 10, "attention" from 30, "danger" from 60, where a scene misleads.',
        octicon: 'cloud',
      },
    ],
  },
  catalog: '',
  components: [],
};

export const EARTH_INDEX_UI_0_0_1: UISpec = {
  id: 'earth-index',
  version: '0.0.1',
  name: 'Index and change',
  description:
    'An index computed from the pixels (NDVI, NDWI, NBR) over an area on each date, the change between the dates, its map and what limits the reading (show_index_result).',
  emoji: '🌿',
  octicon: 'graph',
  plugin: '@datalayer/agent-plugin-earth-index',
  folder: 'earth-index',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/earth-index',
    export: 'EarthIndexPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const EARTH_SCENES_UI_0_0_1: UISpec = {
  id: 'earth-scenes',
  version: '0.0.1',
  name: 'Satellite scenes',
  description:
    'The satellite scenes found, by date, each with its collection, sensor and cloud cover as the catalogue gave them (show_scenes).',
  emoji: '🛰️',
  octicon: 'globe',
  plugin: '@datalayer/agent-plugin-earth-scenes',
  folder: 'earth-scenes',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/earth-scenes',
    export: 'EarthScenesPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const INPUT_PROMPT_UI_0_0_1: UISpec = {
  id: 'input-prompt',
  version: '0.0.1',
  name: 'Composer',
  description: 'Where you write to the agent, under or over the conversation.',
  emoji: '✏️',
  octicon: 'pencil',
  plugin: '@datalayer/agent-plugin-input-prompt',
  folder: 'input-prompt',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/input-prompt',
    export: 'InputPromptPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.composer'],
    commands: [],
  },
  contributionPoints: ['agent.prompt.panel'],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const INVOICE_APPROVAL_UI_0_0_1: UISpec = {
  id: 'invoice-approval',
  version: '0.0.1',
  name: 'Invoice approval',
  description:
    "The invoices of the session's company as the agent read them in Odoo, the overdue first, with what is still due, Details on each and Approve on each draft; each press is sent back as your next turn and the agent posts an approved invoice through its tools (show_invoices). What a policy refuses, or an approval holds, is said in a sentence.",
  emoji: '🧾',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-invoice-approval',
  folder: 'invoice-approval',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/invoice-approval',
    export: 'InvoiceApprovalPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const LINKEDIN_LINK_UI_0_0_1: UISpec = {
  id: 'linkedin-link',
  version: '0.0.1',
  name: 'Link LinkedIn',
  description:
    "Link LinkedIn in Settings, in the chat's title bar, while your LinkedIn is not linked through Datalayer or its 60-day grant lapsed; brought by the datalayer-social LinkedIn tools, never for an anonymous visitor.",
  emoji: '🔗',
  octicon: 'link',
  plugin: '@datalayer/agent-plugin-linkedin-link',
  folder: 'linkedin-link',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/linkedin-link',
    export: 'linkedInLinkPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatBanner'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['banner', 'header'],
  catalog: '',
  components: [],
};

export const LINKEDIN_POST_PREVIEW_UI_0_0_1: UISpec = {
  id: 'linkedin-post-preview',
  version: '0.0.1',
  name: 'LinkedIn post preview',
  description:
    'A post or comment on LinkedIn as it will stand there, with its length and its image, above its approval (post_to_linkedin, comment_on_linkedin).',
  emoji: '💼',
  octicon: 'megaphone',
  plugin: '@datalayer/agent-plugin-linkedin-post-preview',
  folder: 'linkedin-post-preview',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/linkedin-post-preview',
    export: 'LinkedInPostPreviewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const MODELS_UI_0_0_1: UISpec = {
  id: 'models',
  version: '0.0.1',
  name: 'Models',
  description: 'Which model answers, and the models you may choose from.',
  emoji: '🧠',
  octicon: 'cpu',
  plugin: '@datalayer/agent-plugin-models',
  folder: 'models',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/models',
    export: 'ModelsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.command'],
    commands: ['models'],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const NOTEBOOK_HEADER_UI_0_0_2: UISpec = {
  id: 'notebook-header',
  version: '0.0.2',
  name: 'Notebook header',
  description:
    "The Data Analyst's title bar: the dataset it works on, what has run, and a button that asks for a profile of the data.",
  emoji: '📓',
  octicon: 'table',
  plugin: '@datalayer/agent-plugin-notebook-header',
  folder: 'notebook-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/notebook-header',
    export: 'notebookHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_notebook_header',
    when: 'Call it once you know the dataset (its name and size as the label of dataset), and after notebook work to say what ran. Do not call it for a document-only or spreadsheet-only request. Never imply that the public demo lacks a notebook or kernel: report only the cells actually run or a cell failure.',
    items: [
      {
        id: 'dataset',
        kind: 'indicator',
        display: 'label',
        label: 'Dataset',
        description:
          'The dataset being worked on, such as "orders.csv · 2,493 rows".',
        octicon: 'table',
      },
      {
        id: 'run',
        kind: 'indicator',
        display: 'status',
        label: 'Run',
        description:
          'What ran in the mounted notebook, said honestly, such as "3 cells run" (tone "success") or "Cell failed" (tone "danger"). Do not update this indicator for document-only or spreadsheet-only work.',
        octicon: 'play',
      },
      {
        id: 'profile',
        kind: 'action',
        label: 'Profile data',
        description: 'Asks for a profile of every column.',
        octicon: 'search',
        message:
          'Profile every column — types, missing values, and ranges that look wrong.',
      },
    ],
  },
  catalog: '',
  components: [],
};

export const NOTEBOOK_TOOLBAR_UI_0_0_1: UISpec = {
  id: 'notebook-toolbar',
  version: '0.0.1',
  name: 'Notebook toolbar',
  description: 'Shows what the notebook is running on.',
  emoji: '🟢',
  octicon: 'circle',
  plugin: '@datalayer/agent-plugin-notebook-toolbar',
  folder: 'notebook-toolbar',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/notebook-toolbar',
    export: 'NotebookToolbarPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.notebook.toolbar'],
    commands: [],
  },
  contributionPoints: ['agent.notebook.toolbar.item'],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const NOTEBOOK_VIEW_UI_0_0_1: UISpec = {
  id: 'notebook-view',
  version: '0.0.1',
  name: 'Notebook button',
  description: 'The notebook beside the conversation, from under the composer.',
  emoji: '📓',
  octicon: 'rows',
  plugin: '@datalayer/agent-plugin-notebook-view',
  folder: 'notebook-view',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/notebook-view',
    export: 'NotebookViewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const NOTEBOOK_UI_0_0_1: UISpec = {
  id: 'notebook',
  version: '0.0.1',
  name: 'Notebook',
  description: 'A notebook beside the conversation, its code run as you go.',
  emoji: '📓',
  octicon: 'rows',
  plugin: '@datalayer/agent-plugin-notebook',
  folder: 'notebook',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/notebook',
    export: 'NotebookPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.surface', 'agent.command'],
    commands: ['notebook'],
  },
  contributionPoints: ['agent.notebook.opening', 'agent.notebook.toolbar'],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const NOTICES_UI_0_0_1: UISpec = {
  id: 'notices',
  version: '0.0.1',
  name: 'Notices',
  description:
    'A short notice the agent slides in from an edge of the chat for a few seconds: info, success, warning or error, a title and a line, said to come from the agent.',
  emoji: '🔔',
  octicon: 'bell',
  plugin: '@datalayer/agent-plugin-notices',
  folder: 'notices',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/notices',
    export: 'NoticesPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.viewOverlay'],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const ODOO_CONTEXT_UI_0_0_1: UISpec = {
  id: 'odoo-context',
  version: '0.0.1',
  name: 'Odoo company and period',
  description:
    "The Odoo company the agent works in and the period it reads, in the chat's title bar, from what Odoo answered (odoo_get_context) and the balances it showed.",
  emoji: '🏢',
  octicon: 'briefcase',
  plugin: '@datalayer/agent-plugin-odoo-context',
  folder: 'odoo-context',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/odoo-context',
    export: 'odooContextPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const OPEN_INVOICES_UI_0_0_1: UISpec = {
  id: 'open-invoices',
  version: '0.0.1',
  name: 'Open invoices',
  description:
    "A button in the chat's title bar that asks for the open invoices, the drafts to approve and those posted and not fully paid, as your turn; the plugin calls no tool. In French and English.",
  emoji: '📂',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-open-invoices',
  folder: 'open-invoices',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/open-invoices',
    export: 'openInvoicesPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader.action'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header'],
  catalog: '',
  components: [],
};

export const PAGE_DECK_UI_0_0_1: UISpec = {
  id: 'page-deck',
  version: '0.0.1',
  name: 'Deck in the page',
  description:
    'A deck the agent builds in the conversation, slide by slide, with tools run in the page: shown as it is built, its notes under it, presented full screen.',
  emoji: '🎞️',
  octicon: 'project',
  plugin: '@datalayer/agent-plugin-page-deck',
  folder: 'page-deck',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-deck',
    export: 'PageDeckPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message', 'right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_DOCUMENT_UI_0_0_1: UISpec = {
  id: 'page-document',
  version: '0.0.1',
  name: 'Document in the page',
  description:
    'A Lexical rich-text document the agent creates and edits with stable block tools, shown in a named side-panel tab and using the same editor as a Space document.',
  emoji: '📄',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-page-document',
  folder: 'page-document',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-document',
    export: 'PageDocumentPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_EXCALIDRAW_UI_0_0_1: UISpec = {
  id: 'page-excalidraw',
  version: '0.0.1',
  name: 'Excalidraw in the page',
  description:
    'Drawings the agent makes in the conversation on an Excalidraw canvas, with tools run in the page: shown as they are drawn, editable by the person, its shapes bound so they move together.',
  emoji: '🖌️',
  octicon: 'paintbrush',
  plugin: '@datalayer/agent-plugin-page-excalidraw',
  folder: 'page-excalidraw',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-excalidraw',
    export: 'PageExcalidrawPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message', 'right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_LAYOUT_UI_0_0_1: UISpec = {
  id: 'page-layout',
  version: '0.0.1',
  name: 'Page layout',
  description:
    'The work on a centred sheet like a document, the composer above it and the conversation in a panel beside it; or the conversation and the work side by side.',
  emoji: '📄',
  octicon: 'file',
  plugin: '@datalayer/agent-plugin-page-layout',
  folder: 'page-layout',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-layout',
    export: 'AgentPageLayoutPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.header'],
    points: ['agent.chat.layout', 'agent.prompt.panel'],
    commands: [],
  },
  contributionPoints: [],
  settings: {
    type: 'object',
    properties: {
      arrangement: {
        type: 'string',
        title: 'Arrangement',
        description:
          'The work on a sheet with the conversation in a panel, or both side by side.',
        enum: ['page', 'split'],
        default: 'page',
      },
      turnPanel: {
        type: 'string',
        title: 'Current turn',
        description: 'Where the current turn hangs on the composer.',
        enum: ['below', 'above', 'none'],
        default: 'below',
      },
      turnPanelFooter: {
        type: 'string',
        title: 'Under the reply',
        description:
          'What is drawn under the reply: everything, its actions, or nothing.',
        enum: ['full', 'actions', 'none'],
        default: 'full',
      },
      prompt: {
        type: 'string',
        title: 'Composer',
        description: 'Docked above the sheet, or floating over it.',
        enum: ['docked', 'floating'],
        default: 'docked',
      },
      promptAnchor: {
        type: 'string',
        title: 'Floating composer starts',
        description: 'The edge a floating composer starts at.',
        enum: ['top', 'bottom'],
        default: 'top',
      },
      pageSize: {
        type: 'object',
        title: 'Sheet',
        description:
          'The sheet: free at its reading width when unsaid, or a paper (letter, a4) whose width it takes, with a width or a height of its own over either.',
        properties: {
          format: {
            type: 'string',
            title: 'Paper',
            description: 'The paper the sheet is.',
            enum: ['free', 'letter', 'a4'],
          },
          width: {
            type: 'number',
            title: 'Width',
            description:
              "The sheet's width in pixels; over a paper, it replaces the paper's.",
          },
          height: {
            type: 'number',
            title: 'Height',
            description:
              "The sheet's least height in pixels; what is past it grows the sheet.",
          },
        },
      },
    },
  },
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const PAGE_MERMAID_UI_0_0_1: UISpec = {
  id: 'page-mermaid',
  version: '0.0.1',
  name: 'Mermaid in the page',
  description:
    "Mermaid diagrams the agent writes in the conversation, with tools run in the page: each source checked by Mermaid's parser before it is shown, drawn in the page's colours, its source a click away.",
  emoji: '🧜',
  octicon: 'workflow',
  plugin: '@datalayer/agent-plugin-page-mermaid',
  folder: 'page-mermaid',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-mermaid',
    export: 'PageMermaidPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message', 'right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_NOTEBOOK_UI_0_0_1: UISpec = {
  id: 'page-notebook',
  version: '0.0.1',
  name: 'Notebook in the page',
  description:
    'A live Jupyter notebook the agent reads, writes and runs in a named side-panel tab.',
  emoji: '📓',
  octicon: 'rows',
  plugin: '@datalayer/agent-plugin-page-notebook',
  folder: 'page-notebook',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-notebook',
    export: 'PageNotebookPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_REACT_FLOW_UI_0_0_1: UISpec = {
  id: 'page-react-flow',
  version: '0.0.1',
  name: 'React Flow in the page',
  description:
    'An editable node-and-link diagram shared by the person and the agent, with stable element IDs: the agent can read shapes the person drew, then insert, move and link them.',
  emoji: '🔀',
  octicon: 'workflow',
  plugin: '@datalayer/agent-plugin-page-react-flow',
  folder: 'page-react-flow',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-react-flow',
    export: 'PageReactFlowPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message', 'right', 'left'],
  catalog: '',
  components: [],
};

export const PAGE_SHEET_UI_0_0_1: UISpec = {
  id: 'page-sheet',
  version: '0.0.1',
  name: 'Sheet in the page',
  description:
    'A spreadsheet the agent fills in the conversation, with tools run in the page: shown as it is built, editable by the person, its formulas computed by Datalayer Cells, exported as CSV.',
  emoji: '📑',
  octicon: 'table',
  plugin: '@datalayer/agent-plugin-page-sheet',
  folder: 'page-sheet',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/page-sheet',
    export: 'PageSheetPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message', 'right', 'left'],
  catalog: '',
  components: [],
};

export const PLUGIN_MANAGER_UI_0_0_1: UISpec = {
  id: 'plugin-manager',
  version: '0.0.1',
  name: 'Plugins',
  description:
    "A plug button in the chat's footer, in its row under the prompt (`agent.promptStatus`, usable while the prompt is closed), that opens the plugins manager in a dialog over the page: every plugin of the agent's platform, filtered by name, each with a switch to turn it off and back on while the agent runs. Every agent has it, listed in its `ui` or not, unless its spec leaves it out (`interface.plugin_manager_disabled: true`). Needs no connection: an anonymous visitor has it.",
  emoji: '🔌',
  octicon: 'plug',
  plugin: '@datalayer/agent-plugin-plugin-manager',
  folder: 'plugin-manager',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/plugin-manager',
    export: 'pluginManagerPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.promptStatus'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['footer', 'header'],
  catalog: '',
  components: [],
};

export const POPPY_PURCHASE_UI_0_0_1: UISpec = {
  id: 'poppy-purchase',
  version: '0.0.1',
  name: 'Approve a purchase',
  description:
    "A company's operation you approve, in the chat: the company, its summary and every term, the exact revision and until when it holds, above the chat's own approval (pap_confirm).",
  emoji: '💳',
  octicon: 'credit-card',
  plugin: '@datalayer/agent-plugin-poppy-purchase',
  folder: 'poppy-purchase',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/poppy-purchase',
    export: 'PapPurchasePlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const POPPY_SIGN_IN_UI_0_0_1: UISpec = {
  id: 'poppy-sign-in',
  version: '0.0.1',
  name: 'Sign in at a company',
  description:
    'Where your agent asks you to sign in at a company: its page, the code, and until when.',
  emoji: '🔑',
  octicon: 'sign-in',
  plugin: '@datalayer/agent-plugin-poppy-sign-in',
  folder: 'poppy-sign-in',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/poppy-sign-in',
    export: 'PapSignInPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['mcp-apps'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const PRODUCT_CARDS_UI_0_0_1: UISpec = {
  id: 'product-cards',
  version: '0.0.1',
  name: 'Product cards',
  description:
    "Products as cards — photo, title, price, rating and stock, a grid for a list — and a quote or a test order with each product's photo and the total (list_products, find_products, get_product, quote_basket, place_test_order).",
  emoji: '🛍️',
  octicon: 'apps',
  plugin: '@datalayer/agent-plugin-product-cards',
  folder: 'product-cards',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/product-cards',
    export: 'ProductCardsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const PRODUCT_COMPARISON_UI_0_0_1: UISpec = {
  id: 'product-comparison',
  version: '0.0.1',
  name: 'Product comparison',
  description:
    'The products the agent compared, side by side — price, variant, availability, rating, seller and photo — and the one it would pick with why (show_comparison).',
  emoji: '📊',
  octicon: 'table',
  plugin: '@datalayer/agent-plugin-product-comparison',
  folder: 'product-comparison',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/product-comparison',
    export: 'ProductComparisonPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const PROMPT_UI_0_0_1: UISpec = {
  id: 'prompt',
  version: '0.0.1',
  name: 'Floating composer',
  description:
    'The composer in a card you move over the page, and the commands that bring it back or start over.',
  emoji: '🪶',
  octicon: 'paper-airplane',
  plugin: '@datalayer/agent-plugin-prompt',
  folder: 'prompt',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/prompt',
    export: 'PromptPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: ['agent.command'],
    commands: ['new', 'prompt'],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const PUBLIC_LIBRARY_UI_0_0_1: UISpec = {
  id: 'public-library',
  version: '0.0.1',
  name: 'Public Library',
  description:
    "Datalayer's public artifacts searched and listed as A2UI cards in the conversation, with confirmed publication of an item owned by the signed-in person.",
  emoji: '📚',
  octicon: 'book',
  plugin: '@datalayer/agent-plugin-public-library',
  folder: 'public-library',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/public-library',
    export: 'PublicLibraryPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const SCROLLBAR_UI_0_0_1: UISpec = {
  id: 'scrollbar',
  version: '0.0.1',
  name: 'Scrollbar',
  description:
    "A discreet scrollbar, thin and in the theme's colors, on everything that scrolls.",
  emoji: '↕️',
  octicon: 'unfold',
  plugin: '@datalayer/agent-plugin-scrollbar',
  folder: 'scrollbar',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/scrollbar',
    export: 'AgentScrollbarPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const SHOP_HEADER_UI_0_0_1: UISpec = {
  id: 'shop-header',
  version: '0.0.1',
  name: 'Shopping header',
  description:
    "The Shopper's title bar: the basket it is putting together (items and total), a budget drop-down, and whether a purchase waits for the person's approval.",
  emoji: '🛍️',
  octicon: 'package',
  plugin: '@datalayer/agent-plugin-shop-header',
  folder: 'shop-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/shop-header',
    export: 'shopHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_shop_header',
    when: "Call it each time the basket changes (how many items, and the total as its label), when an order is proposed and waits for the person's approval, and again once it is confirmed or dropped.",
    items: [
      {
        id: 'basket',
        kind: 'indicator',
        display: 'counter',
        label: 'Basket',
        description:
          'How many items the basket holds, and its total as the label (such as "$84.00"). Nothing is bought by showing it.',
        octicon: 'package',
      },
      {
        id: 'budget',
        kind: 'choice',
        label: 'Budget',
        description: 'The most the person wants to spend on the basket.',
        octicon: 'credit-card',
        default: 'none',
        says: "The person's budget for the whole basket, chosen in the chat's header: {label}. Keep the basket within it, and say so when something does not fit.",
        options: [
          {
            id: 'none',
            label: 'No limit',
            says: '',
          },
          {
            id: '50',
            label: 'Under $50',
          },
          {
            id: '100',
            label: 'Under $100',
          },
          {
            id: '250',
            label: 'Under $250',
          },
        ],
      },
      {
        id: 'approval',
        kind: 'indicator',
        display: 'status',
        label: 'Approval',
        description:
          'Whether a purchase waits for the person\'s approval. Show it with the tone "attention" while one waits, and take it off (visible false) once it is confirmed or dropped.',
        octicon: 'shield-check',
      },
    ],
  },
  supersedes: ['basket-total'],
  catalog: '',
  components: [],
};

export const SHOPPING_BASKET_UI_0_0_1: UISpec = {
  id: 'shopping-basket',
  version: '0.0.1',
  name: 'Shopping basket',
  description:
    'The basket the agent put together: each item with its photo, its seller and price, the shipping and the total summed by the tool; nothing is bought from it (show_basket).',
  emoji: '🛒',
  octicon: 'package',
  plugin: '@datalayer/agent-plugin-shopping-basket',
  folder: 'shopping-basket',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/shopping-basket',
    export: 'ShoppingBasketPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const SIDE_PANELS_UI_0_0_1: UISpec = {
  id: 'side-panels',
  version: '0.0.1',
  name: 'Side panels',
  description:
    "The agent opens and closes the chat's left and right panels and selects a named tab when several UI components are placed there: the deck it builds, the sheet it fills, its diagrams or controls.",
  emoji: '🗂️',
  octicon: 'sidebar-expand',
  plugin: '@datalayer/agent-plugin-side-panels',
  folder: 'side-panels',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/side-panels',
    export: 'SidePanelsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const SOCIAL_ACCOUNTS_UI_0_0_1: UISpec = {
  id: 'social-accounts',
  version: '0.0.1',
  name: 'Linked social accounts',
  description:
    'Which of X, Bluesky and LinkedIn you linked, as whom, and whether each posts, reads or needs connecting again: drawn where the Marketer reads your accounts (social_accounts).',
  emoji: '🪪',
  octicon: 'person',
  plugin: '@datalayer/agent-plugin-social-accounts',
  folder: 'social-accounts',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/social-accounts',
    export: 'socialAccountsPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'message'],
  catalog: '',
  components: [],
};

export const SOCIAL_HEADER_UI_0_0_1: UISpec = {
  id: 'social-header',
  version: '0.0.1',
  name: 'Social header',
  description:
    "The Marketer's title bar: a drop-down for the network it drafts for, and how many drafts wait for the person's approval.",
  emoji: '📣',
  octicon: 'megaphone',
  plugin: '@datalayer/agent-plugin-social-header',
  folder: 'social-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/social-header',
    export: 'socialHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_social_header',
    when: "Call it each time the number of drafts waiting for the person's approval changes: after you show a draft, and after one is approved, posted or dropped.",
    items: [
      {
        id: 'network',
        kind: 'choice',
        label: 'Network',
        description: 'The network the next drafts are written for.',
        octicon: 'broadcast',
        default: 'all',
        says: "Chosen in the chat's header: draft for {label}, in that network's own voice and length, unless the person names another.",
        options: [
          {
            id: 'all',
            label: 'All networks',
            says: '',
          },
          {
            id: 'x',
            label: 'X',
          },
          {
            id: 'bluesky',
            label: 'Bluesky',
          },
          {
            id: 'linkedin',
            label: 'LinkedIn',
          },
          {
            id: 'discord',
            label: 'Discord',
          },
        ],
      },
      {
        id: 'drafts',
        kind: 'indicator',
        display: 'counter',
        label: 'Drafts to approve',
        description:
          'How many drafts wait for the person\'s approval; nothing is posted before it. Tone "attention" while some wait, and visible false at none.',
        octicon: 'pencil',
      },
    ],
  },
  catalog: '',
  components: [],
};

export const SPACES_UI_0_1_0: UISpec = {
  id: 'spaces',
  version: '0.1.0',
  name: 'Datalayer Spaces',
  description:
    "The person's Datalayer Spaces on the page: browsed as a tree or a list, with a filter and a wide view, in the shell's sidebar or a side panel beside the conversation; each artifact opened in the application of the page that opens its type (a deck in Decks, a document in Docs, a spreadsheet in Cells, a notebook in Notebooks) or, in the side panel, a document or a notebook in a tab of its own (a Lexical editor, a notebook view), and saved back, by the agent or by the person.",
  emoji: '🗃️',
  octicon: 'repo',
  plugin: '@datalayer/agent-plugin-spaces',
  folder: 'spaces',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/spaces',
    export: 'SpacesPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['sidebar', 'root'],
    points: [
      'agent.chat.extras',
      'reactor.ui.renderer',
      'reactor.ui.toolBinding',
    ],
    commands: ['spaces.browse', 'spaces.signIn'],
  },
  contributionPoints: [],
  settings: {
    type: 'object',
    properties: {
      slot: {
        type: 'string',
        title: 'Browser slot',
        description: 'The shell slot the browser of the spaces renders in.',
        default: 'sidebar',
      },
      order: {
        type: 'number',
        title: 'Order',
        description:
          "The browser's place among that slot's components; equal orders keep plugin order.",
        default: 0,
      },
      title: {
        type: 'string',
        title: 'Heading',
        description: 'The heading of the browser.',
        default: 'Spaces',
      },
      dialogSlot: {
        type: 'string',
        title: 'Dialog slot',
        description:
          'The slot the sign-in and wide-view dialogs mount in, rendered once at the root.',
        default: 'root',
      },
    },
  },
  renderers: [],
  placements: ['right', 'left'],
  catalog: '',
  components: [],
};

export const SPREADSHEET_VIEW_UI_0_0_1: UISpec = {
  id: 'spreadsheet-view',
  version: '0.0.1',
  name: 'Spreadsheet button',
  description:
    'The spreadsheet beside the conversation, from under the composer.',
  emoji: '🧮',
  octicon: 'table',
  plugin: '@datalayer/agent-plugin-spreadsheet-view',
  folder: 'spreadsheet-view',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/spreadsheet-view',
    export: 'SpreadsheetViewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.promptAction'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const SPREADSHEET_UI_0_0_1: UISpec = {
  id: 'spreadsheet',
  version: '0.0.1',
  name: 'Spreadsheet',
  description: 'A workbook beside the conversation, drawn by Datalayer Cells.',
  emoji: '🧮',
  octicon: 'table',
  plugin: '@datalayer/agent-plugin-spreadsheet',
  folder: 'spreadsheet',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/spreadsheet',
    export: 'SpreadsheetPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['agent.chat.surface', 'agent.command'],
    commands: ['spreadsheet'],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const STRIPE_CHECKOUT_UI_0_0_1: UISpec = {
  id: 'stripe-checkout',
  version: '0.0.1',
  name: 'Stripe checkout',
  description:
    "A Stripe Checkout Session the agent created, as an A2UI card: its line items, total and currency, test mode said; Checkout opens Stripe's own page, where the person pays — no card data is ever typed in the chat — and the session's status (paid, open or expired) shows when they are back. A live session is refused.",
  emoji: '💳',
  octicon: 'credit-card',
  plugin: '@datalayer/agent-plugin-stripe-checkout',
  folder: 'stripe-checkout',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/stripe-checkout',
    export: 'StripeCheckoutPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const SUBAGENT_ACTIVITY_UI_0_0_1: UISpec = {
  id: 'subagent-activity',
  version: '0.0.1',
  name: 'Delegated work',
  description:
    'The face of an agent yours handed work to, pulsing while it works.',
  emoji: '👥',
  octicon: 'people',
  plugin: '@datalayer/agent-plugin-subagent-activity',
  folder: 'subagent-activity',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/subagent-activity',
    export: 'SubagentActivityPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.inpromptMenu'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const TRIAL_BALANCE_UI_0_0_1: UISpec = {
  id: 'trial-balance',
  version: '0.0.1',
  name: 'Trial balance',
  description:
    "Each account's debit, credit and balance for a period, with the totals and whether they agree (show_trial_balance).",
  emoji: '⚖️',
  octicon: 'law',
  plugin: '@datalayer/agent-plugin-trial-balance',
  folder: 'trial-balance',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trial-balance',
    export: 'TrialBalancePlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const TRIP_BUDGET_UI_0_0_1: UISpec = {
  id: 'trip-budget',
  version: '0.0.1',
  name: 'Trip budget',
  description:
    'What the trip costs, line by line, quotes apart from estimates, the total and what is left of your budget (show_trip_budget).',
  emoji: '💰',
  octicon: 'credit-card',
  plugin: '@datalayer/agent-plugin-trip-budget',
  folder: 'trip-budget',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-budget',
    export: 'TripBudgetPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const TRIP_HEADER_UI_0_0_1: UISpec = {
  id: 'trip-header',
  version: '0.0.1',
  name: 'Trip header',
  description:
    "The Traveller's title bar: the trip being planned (where and when), a drop-down for how many travel, and how many options are ready to compare.",
  emoji: '🧭',
  octicon: 'paper-airplane',
  plugin: '@datalayer/agent-plugin-trip-header',
  folder: 'trip-header',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-header',
    export: 'tripHeaderPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: ['agent.chat.extras', 'agent.runProps'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'right', 'left'],
  header: {
    tool: 'set_trip_header',
    when: 'Call it once the trip is known (where and when, as the label of trip), and each time you have options ready to compare (their number). Nothing is booked by showing it.',
    items: [
      {
        id: 'trip',
        kind: 'indicator',
        display: 'label',
        label: 'Trip',
        description:
          'The trip being planned, in a few words, such as "Lisbon · 12–15 Mar". Nothing is booked.',
        octicon: 'paper-airplane',
      },
      {
        id: 'travellers',
        kind: 'choice',
        label: 'Travellers',
        description: 'How many people travel.',
        octicon: 'people',
        default: '2',
        says: "Chosen in the chat's header: the trip is for {label}. Price flights, stays and totals for that many.",
        options: [
          {
            id: '1',
            label: '1 traveller',
          },
          {
            id: '2',
            label: '2 travellers',
          },
          {
            id: '3',
            label: '3 travellers',
          },
          {
            id: '4',
            label: '4 travellers',
          },
        ],
      },
      {
        id: 'options',
        kind: 'indicator',
        display: 'counter',
        label: 'Options ready',
        description:
          'How many flight and stay options are ready for the person to compare; its label says of what, such as "options ready".',
        octicon: 'list-unordered',
      },
    ],
  },
  supersedes: ['trip-summary'],
  catalog: '',
  components: [],
};

export const TRIP_ITINERARY_UI_0_0_1: UISpec = {
  id: 'trip-itinerary',
  version: '0.0.1',
  name: 'Trip itinerary',
  description:
    'The trip day by day: each stop with its time and place, and the place on a map (show_itinerary).',
  emoji: '🗺️',
  octicon: 'calendar',
  plugin: '@datalayer/agent-plugin-trip-itinerary',
  folder: 'trip-itinerary',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-itinerary',
    export: 'TripItineraryPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const TRIP_MAP_UI_0_0_1: UISpec = {
  id: 'trip-map',
  version: '0.0.1',
  name: 'Trip map',
  description:
    "The places of each trip option on a map — numbered by day, one option at a time — over Overture Maps' open basemap, with its attribution (show_trip_map). The map library loads only when the card is drawn.",
  emoji: '🗺️',
  octicon: 'location',
  plugin: '@datalayer/agent-plugin-trip-map',
  folder: 'trip-map',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-map',
    export: 'TripMapPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const TRIP_OPTIONS_UI_0_0_1: UISpec = {
  id: 'trip-options',
  version: '0.0.1',
  name: 'Trip options',
  description:
    'Up to three trips side by side, each with its dates, price and highlights; you choose one and the choice goes back to the agent (show_trip_options).',
  emoji: '🧳',
  octicon: 'briefcase',
  plugin: '@datalayer/agent-plugin-trip-options',
  folder: 'trip-options',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-options',
    export: 'TripOptionsPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const TRIP_SUMMARY_UI_0_0_1: UISpec = {
  id: 'trip-summary',
  version: '0.0.1',
  name: 'Trip being planned',
  description:
    "The trip being planned, in the chat's title bar: where and when, and its budget so far, read from the trip the agent showed (show_itinerary, show_trip_options, show_trip_budget).",
  emoji: '🧭',
  octicon: 'paper-airplane',
  plugin: '@datalayer/agent-plugin-trip-summary',
  folder: 'trip-summary',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/trip-summary',
    export: 'tripSummaryPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const VAT_SUMMARY_UI_0_0_1: UISpec = {
  id: 'vat-summary',
  version: '0.0.1',
  name: 'VAT summary',
  description:
    "The VAT return's boxes for a period, what is due and deductible, and the net to pay or to be refunded; nothing is filed from it (show_vat_summary).",
  emoji: '💶',
  octicon: 'checklist',
  plugin: '@datalayer/agent-plugin-vat-summary',
  folder: 'vat-summary',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/vat-summary',
    export: 'VatSummaryPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const WINDOW_FRAME_UI_0_0_1: UISpec = {
  id: 'window-frame',
  version: '0.0.1',
  name: 'Window',
  description:
    'Draws the editor as a window, with room in its title bar for controls and actions.',
  emoji: '🪟',
  octicon: 'browser',
  plugin: '@datalayer/agent-plugin-window-frame',
  folder: 'window-frame',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/window-frame',
    export: 'WindowFramePlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: ['agent.header', 'agent.window.controls'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: [],
  catalog: '',
  components: [],
};

export const X_BUDGET_UI_0_0_1: UISpec = {
  id: 'x-budget',
  version: '0.0.1',
  name: 'X budget',
  description:
    "What is left of your X budget today, in the chat's title bar, read from the agent's X budget guardrail (x-api-budget); never for an anonymous visitor.",
  emoji: '💲',
  octicon: 'meter',
  plugin: '@datalayer/agent-plugin-x-budget',
  folder: 'x-budget',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/x-budget',
    export: 'xBudgetPlugin',
    kind: 'factory',
  },
  contributions: {
    slots: ['agent.chatHeader'],
    points: [],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: [],
  placements: ['header', 'footer'],
  catalog: '',
  components: [],
};

export const X_POST_PREVIEW_UI_0_0_1: UISpec = {
  id: 'x-post-preview',
  version: '0.0.1',
  name: 'X post preview',
  description:
    'A post or reply on X as it will stand there, with its length against the 280 characters X takes and its images, above its approval (post_to_x, reply_on_x).',
  emoji: '𝕏',
  octicon: 'megaphone',
  plugin: '@datalayer/agent-plugin-x-post-preview',
  folder: 'x-post-preview',
  implementation: {
    package: '@datalayer/agent-runtimes',
    module: 'lib/agents/plugins/x-post-preview',
    export: 'XPostPreviewPlugin',
    kind: 'plugin',
  },
  contributions: {
    slots: [],
    points: ['reactor.ui.renderer', 'reactor.ui.toolBinding'],
    commands: [],
  },
  contributionPoints: [],
  settings: {},
  renderers: ['a2ui'],
  placements: ['message'],
  catalog: '',
  components: [],
};

export const UI_CATALOGUE: Record<string, UISpec> = {
  'a2ui-surface': A2UI_SURFACE_UI_0_0_1,
  'a2ui-view': A2UI_VIEW_UI_0_0_1,
  'accounting-actions': ACCOUNTING_ACTIONS_UI_0_0_1,
  agentspecs: AGENTSPECS_UI_0_0_1,
  'analysis-header': ANALYSIS_HEADER_UI_0_0_1,
  'app-activity': APP_ACTIVITY_UI_0_0_1,
  'app-components': APP_COMPONENTS_UI_0_0_1,
  'app-computer': APP_COMPUTER_UI_0_0_1,
  'app-elements': APP_ELEMENTS_UI_0_0_1,
  'app-page': APP_PAGE_UI_0_0_1,
  'app-rules': APP_RULES_UI_0_0_1,
  'aws-header': AWS_HEADER_UI_0_0_1,
  'aws-savings-badge': AWS_SAVINGS_BADGE_UI_0_0_1,
  'aws-savings': AWS_SAVINGS_UI_0_0_1,
  'bank-reconciliation': BANK_RECONCILIATION_UI_0_0_1,
  'basket-total': BASKET_TOTAL_UI_0_0_1,
  'belgian-federal': BELGIAN_FEDERAL_UI_0_0_1,
  'bluesky-post-preview': BLUESKY_POST_PREVIEW_UI_0_0_1,
  'books-header': BOOKS_HEADER_UI_0_0_1,
  'browser-session': BROWSER_SESSION_UI_0_0_1,
  'canvas-blocks': CANVAS_BLOCKS_UI_0_0_1,
  'canvas-parts': CANVAS_PARTS_UI_0_0_1,
  'chat-extras': CHAT_EXTRAS_UI_0_0_1,
  'chat-header': CHAT_HEADER_UI_0_0_1,
  'chat-view': CHAT_VIEW_UI_0_0_1,
  chat: CHAT_UI_0_0_1,
  commands: COMMANDS_UI_0_0_1,
  'composer-portal': COMPOSER_PORTAL_UI_0_0_1,
  'document-toolbar': DOCUMENT_TOOLBAR_UI_0_0_1,
  'document-view': DOCUMENT_VIEW_UI_0_0_1,
  document: DOCUMENT_UI_0_0_1,
  'earth-area': EARTH_AREA_UI_0_0_1,
  'earth-header': EARTH_HEADER_UI_0_0_1,
  'earth-index': EARTH_INDEX_UI_0_0_1,
  'earth-scenes': EARTH_SCENES_UI_0_0_1,
  'input-prompt': INPUT_PROMPT_UI_0_0_1,
  'invoice-approval': INVOICE_APPROVAL_UI_0_0_1,
  'linkedin-link': LINKEDIN_LINK_UI_0_0_1,
  'linkedin-post-preview': LINKEDIN_POST_PREVIEW_UI_0_0_1,
  models: MODELS_UI_0_0_1,
  'notebook-header': NOTEBOOK_HEADER_UI_0_0_2,
  'notebook-toolbar': NOTEBOOK_TOOLBAR_UI_0_0_1,
  'notebook-view': NOTEBOOK_VIEW_UI_0_0_1,
  notebook: NOTEBOOK_UI_0_0_1,
  notices: NOTICES_UI_0_0_1,
  'odoo-context': ODOO_CONTEXT_UI_0_0_1,
  'open-invoices': OPEN_INVOICES_UI_0_0_1,
  'page-deck': PAGE_DECK_UI_0_0_1,
  'page-document': PAGE_DOCUMENT_UI_0_0_1,
  'page-excalidraw': PAGE_EXCALIDRAW_UI_0_0_1,
  'page-layout': PAGE_LAYOUT_UI_0_0_1,
  'page-mermaid': PAGE_MERMAID_UI_0_0_1,
  'page-notebook': PAGE_NOTEBOOK_UI_0_0_1,
  'page-react-flow': PAGE_REACT_FLOW_UI_0_0_1,
  'page-sheet': PAGE_SHEET_UI_0_0_1,
  'plugin-manager': PLUGIN_MANAGER_UI_0_0_1,
  'poppy-purchase': POPPY_PURCHASE_UI_0_0_1,
  'poppy-sign-in': POPPY_SIGN_IN_UI_0_0_1,
  'product-cards': PRODUCT_CARDS_UI_0_0_1,
  'product-comparison': PRODUCT_COMPARISON_UI_0_0_1,
  prompt: PROMPT_UI_0_0_1,
  'public-library': PUBLIC_LIBRARY_UI_0_0_1,
  scrollbar: SCROLLBAR_UI_0_0_1,
  'shop-header': SHOP_HEADER_UI_0_0_1,
  'shopping-basket': SHOPPING_BASKET_UI_0_0_1,
  'side-panels': SIDE_PANELS_UI_0_0_1,
  'social-accounts': SOCIAL_ACCOUNTS_UI_0_0_1,
  'social-header': SOCIAL_HEADER_UI_0_0_1,
  spaces: SPACES_UI_0_1_0,
  'spreadsheet-view': SPREADSHEET_VIEW_UI_0_0_1,
  spreadsheet: SPREADSHEET_UI_0_0_1,
  'stripe-checkout': STRIPE_CHECKOUT_UI_0_0_1,
  'subagent-activity': SUBAGENT_ACTIVITY_UI_0_0_1,
  'trial-balance': TRIAL_BALANCE_UI_0_0_1,
  'trip-budget': TRIP_BUDGET_UI_0_0_1,
  'trip-header': TRIP_HEADER_UI_0_0_1,
  'trip-itinerary': TRIP_ITINERARY_UI_0_0_1,
  'trip-map': TRIP_MAP_UI_0_0_1,
  'trip-options': TRIP_OPTIONS_UI_0_0_1,
  'trip-summary': TRIP_SUMMARY_UI_0_0_1,
  'vat-summary': VAT_SUMMARY_UI_0_0_1,
  'window-frame': WINDOW_FRAME_UI_0_0_1,
  'x-budget': X_BUDGET_UI_0_0_1,
  'x-post-preview': X_POST_PREVIEW_UI_0_0_1,
};

/** The UI plugin an agent's or an agent's `ui` names, or undefined. */
export function getUI(pluginId: string): UISpec | undefined {
  return UI_CATALOGUE[pluginId];
}

export function listUI(): UISpec[] {
  return Object.values(UI_CATALOGUE);
}

/** The visual components the UI plugins render, by the name a surface gives them. */
export const COMPONENT_CATALOGUE: Record<string, ComponentSpec> =
  Object.fromEntries(
    Object.values(UI_CATALOGUE).flatMap(plugin =>
      plugin.components.map(component => [component.id, component]),
    ),
  );

/** The component a layout names, or undefined. */
export function getComponent(name: string): ComponentSpec | undefined {
  return COMPONENT_CATALOGUE[name];
}

export function listComponents(): ComponentSpec[] {
  return Object.values(COMPONENT_CATALOGUE);
}
