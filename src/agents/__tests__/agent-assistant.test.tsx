/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The floating assistant in the Agent workspace: the character
 * drawn is the one the enabled plugins contribute under the id the
 * agent names, else the person's, else the paper clip; an id nothing
 * contributes is said, not replaced; and it acts out the chat's turn.
 */

import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ThemeProvider } from '@primer/react';
import {
  buildReactorFromPlugins,
  configurePlugin,
  contribution,
  definePlugin,
  signal,
} from '@datalayer/reactor';
import {
  ReactorSlot,
  useReactor,
  useSignalValue,
} from '@datalayer/reactor/react';
import {
  AssistantCharactersPlugin,
  assistantCharacterFor,
  assistantCharactersOf,
} from '../plugins/assistant-characters';
import {
  AgentAssistantPlugin,
  assistantStateOfTurn,
  cornerBottomAbove,
} from '../plugins/assistant';
import { CHAT_WORDS } from '../../chat/words';
import {
  ChatAvailabilityProvider,
  useChatAvailability,
} from '../../chat/base/ChatAvailability';
import { createTurnFeed } from '../plugins/chat/turnState';
import { ComposerView } from '../plugins/input-prompt/ComposerView';
import type { InputPromptProps } from '../../chat/prompt/InputPrompt';
import { usePromptAttachments } from '../../chat/prompt/PromptAttachments';
import { DEFAULT_UPLOADS } from '../agents/uploads';
import type { AgentUploadsSpec } from '../../types/agentspecs';
import type { GivenFile } from '../../components/a2ui/datalayer/FileUpload';
import {
  AgentAssistantCharacter,
  AgentAssistantMenu,
  AgentChatTurn,
  AgentSlots,
  type ChatTurnSnapshot,
} from '../core';
import {
  ASSISTANT_AWAY_KEY,
  ASSISTANT_WORDS,
} from '../../chat/assistant/state';
import type { PresenceState } from '../../chat/presence/presenceStatus';
import { iamStore } from '@datalayer/core/lib/state/substates/IAMState';

const seen = vi.hoisted(() => ({
  approved: [] as string[],
  rejected: [] as string[],
  waiting: [] as Array<Record<string, unknown>>,
}));

// The approvals path answered on (ai-agents `/ws`), as the rules card's
// tests stand it in.
vi.mock('../../hooks/useToolApprovals', () => ({
  useToolApprovalsQuery: () => ({
    data: { approvals: seen.waiting, total: seen.waiting.length },
  }),
  useApproveToolRequest: () => ({
    isPending: false,
    connectionState: 'connected',
    mutate: ({ id }: { id: string }) => seen.approved.push(id),
  }),
  useRejectToolRequest: () => ({
    isPending: false,
    connectionState: 'connected',
    mutate: ({ id }: { id: string }) => seen.rejected.push(id),
  }),
}));

const owl = {
  name: 'Owl',
  frameSize: { width: 10, height: 10 },
  sprite: 'data:,',
  animations: { Idle1_1: { frames: [{ duration: 100, images: [] }] } },
};

const OwlPlugin = definePlugin({
  name: 'test-owl-character',
  contributes: [
    contribution(
      AgentAssistantCharacter,
      { id: 'owl', character: owl },
      { id: 'owl' },
    ),
  ],
});

const turn = signal<ChatTurnSnapshot>({ id: 0, status: 'idle' });
const presence = signal<PresenceState>('idle');

const TurnPlugin = definePlugin({
  name: 'test-chat-turn',
  contributes: [
    contribution(
      AgentChatTurn,
      { id: 'turn', turn, conversation: signal([]), presence },
      { id: 'turn' },
    ),
  ],
});

function Harness({
  plugins,
  workspace,
}: {
  plugins: Parameters<typeof buildReactorFromPlugins>[0];
  workspace?: unknown;
}) {
  const reactor = React.useMemo(
    () => buildReactorFromPlugins(plugins),
    [plugins],
  );
  useReactor(reactor);
  return (
    <ThemeProvider>
      <ReactorSlot slot={AgentSlots.root} props={{ workspace }} />
    </ThemeProvider>
  );
}

const mounted: { root: ReturnType<typeof createRoot>; el: HTMLElement }[] = [];

async function mount(
  plugins: Parameters<typeof buildReactorFromPlugins>[0],
  workspace?: unknown,
  /** What its host says of its conversation (`ChatAvailabilityProvider`). */
  availability?: { disabled: boolean; disableReason?: string },
) {
  const el = document.createElement('div');
  document.body.appendChild(el);
  const root = createRoot(el);
  const harness = <Harness plugins={plugins} workspace={workspace} />;
  await act(async () => {
    root.render(
      availability ? (
        <ChatAvailabilityProvider {...availability}>
          {harness}
        </ChatAvailabilityProvider>
      ) : (
        harness
      ),
    );
  });
  mounted.push({ root, el });
  return el;
}

afterEach(async () => {
  for (const { root, el } of mounted.splice(0)) {
    await act(async () => root.unmount());
    el.remove();
  }
  window.localStorage.removeItem(ASSISTANT_AWAY_KEY);
  window.sessionStorage.removeItem(ASSISTANT_AWAY_KEY);
  turn.value = { id: 0, status: 'idle' };
  presence.value = 'idle';
  seen.waiting.splice(0);
  seen.approved.splice(0);
  seen.rejected.splice(0);
  iamStore.setState({ token: undefined } as never);
});

describe('the character the workspace draws', () => {
  it("is the agent's, over the person's, over the paper clip", async () => {
    const reactor = buildReactorFromPlugins([
      AssistantCharactersPlugin,
      OwlPlugin,
    ]);
    await reactor.start();
    const all = assistantCharactersOf(reactor);
    expect(assistantCharacterFor(all, {})).toMatchObject({
      id: 'paperclip',
      saidBy: 'default',
    });
    expect(assistantCharacterFor(all, { person: 'cat' })).toMatchObject({
      id: 'cat',
      saidBy: 'person',
    });
    expect(
      assistantCharacterFor(all, { app: 'owl', person: 'cat' }),
    ).toMatchObject({ id: 'owl', saidBy: 'app', character: owl });
  });

  it('is never replaced when nothing enabled contributes it: it is said', () => {
    expect(
      assistantCharacterFor([{ id: 'owl', character: owl }], { app: 'robot' }),
    ).toEqual({
      saidBy: 'app',
      problem:
        'This agent names the avatar “robot”, which nothing enabled here draws; the avatars are owl.',
    });
    expect(assistantCharacterFor([], { person: 'owl' })).toMatchObject({
      saidBy: 'person',
      problem: expect.stringContaining('Your settings name'),
    });
    expect(assistantCharacterFor([], {})).toMatchObject({
      saidBy: 'default',
      problem: expect.stringContaining('the avatars are none'),
    });
  });

  it('is drawn over the workspace, from a plugin as from Datalayer', async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      OwlPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { app: 'owl', person: 'cat' }),
    ]);
    const talk = el.querySelector('button[aria-label^="Talk to"]');
    expect(talk?.getAttribute('aria-label')).toBe('Talk to Owl');
    expect(
      el
        .querySelector('[data-assistant-state]')
        ?.getAttribute('data-assistant-state'),
    ).toBe('greeting');
  });

  it("follows the person's choice when the agent names none", async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { person: 'wizard' }),
    ]);
    expect(
      el
        .querySelector('button[aria-label^="Talk to"]')
        ?.getAttribute('aria-label'),
    ).toBe('Talk to Wizard');
  });

  it('says an id no enabled plugin contributes, where it would stand', async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { app: 'owl' }),
    ]);
    expect(el.querySelector('[data-assistant-state]')).toBeNull();
    expect(
      el.querySelector('[data-assistant-problem="app"]')?.textContent,
    ).toContain('This agent names the avatar “owl”');
  });

  it('stays away when the person sent it away for good', async () => {
    window.localStorage.setItem(ASSISTANT_AWAY_KEY, 'always');
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      AgentAssistantPlugin,
    ]);
    expect(el.querySelector('[data-assistant-state]')).toBeNull();
  });
});

describe("the character acts out the chat's turn", () => {
  it('thinks, works, speaks and idles as the chat says, and speaks as the turn goes', () => {
    expect(
      assistantStateOfTurn({ id: 1, status: 'thinking' }, 'thinking'),
    ).toBe('thinking');
    expect(
      assistantStateOfTurn(
        {
          id: 1,
          status: 'streaming',
          activity: 'Adding a cell…',
        },
        'working',
      ),
    ).toBe('working');
    expect(
      assistantStateOfTurn(
        { id: 1, status: 'streaming', assistant: 'Hi' },
        'thinking',
      ),
    ).toBe('speaking');
    expect(assistantStateOfTurn({ id: 1, status: 'done' }, 'idle')).toBe(
      'idle',
    );
    expect(
      assistantStateOfTurn({ id: 1, status: 'done' }, 'idle', {
        arriving: true,
      }),
    ).toBe('greeting');
    expect(assistantStateOfTurn({ id: 1, status: 'done' }, 'waiting')).toBe(
      'waiting',
    );
  });

  it('dozes while its deployment is paused, arriving or not, and says why', async () => {
    expect(
      assistantStateOfTurn({ id: 1, status: 'streaming' }, 'paused', {
        arriving: true,
      }),
    ).toBe('paused');
    expect(
      assistantStateOfTurn({ id: 1, status: 'done' }, 'paused', {
        leaving: true,
      }),
    ).toBe('goodbye');
    presence.value = 'paused';
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      AgentAssistantPlugin,
    ]);
    const stage = el.querySelector('[data-assistant-state]') as HTMLElement;
    expect(stage.getAttribute('data-assistant-state')).toBe('paused');
    await act(async () => {
      stage.dispatchEvent(new MouseEvent('mouseover', { bubbles: true }));
    });
    expect(document.body.textContent).toContain(ASSISTANT_WORDS.paused);
  });

  it('says the newest words in its balloon while the conversation is out of sight', async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      AgentAssistantPlugin,
    ]);
    await act(async () => {
      turn.value = {
        id: 2,
        status: 'streaming',
        assistant: 'The **report** is ready.',
      };
    });
    expect(
      el
        .querySelector('[data-assistant-state]')
        ?.getAttribute('data-assistant-state'),
    ).toBe('greeting');
    expect(document.body.textContent).toContain('The report is ready.');
  });
});

describe('the balloon, as the configuration says', () => {
  it('says what the agent does while a tool runs, and is current when asked', async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { balloon: 'current' }),
    ]);
    expect(
      el
        .querySelector('[data-assistant-state]')
        ?.getAttribute('data-assistant-balloon'),
    ).toBe('current');
    await act(async () => {
      turn.value = {
        id: 3,
        status: 'streaming',
        activity: 'Analyst is adding a cell…',
      };
    });
    const balloon = el.querySelector('[data-speech-balloon]');
    expect(balloon?.getAttribute('data-balloon-display')).toBe('current');
    // What it does, in its own words: the agent's message, drawn by the
    // chat's own components.
    expect(
      balloon?.querySelector(
        '[data-balloon-tool] [data-chat-message="assistant"]',
      )?.textContent,
    ).toBe('Analyst is adding a cell…');
    expect(balloon?.querySelector('[data-balloon-announce]')?.textContent).toBe(
      'Analyst is adding a cell…',
    );
    await act(async () => {
      turn.value = { id: 3, status: 'streaming', assistant: 'One cell added.' };
    });
    expect(el.querySelector('[data-balloon-current-text]')?.textContent).toBe(
      'One cell added.',
    );
  });
});

describe('an approval waits in the balloon', () => {
  const asked = {
    uid: 'ap-1',
    agent_id: 'web-investigator',
    tool_name: 'send_email',
    tool_args: { _rule: 'Send anything: ask me first' },
    status: 'pending',
  };

  it('is answered there with Approve or Deny, on the approvals path', async () => {
    iamStore.setState({ token: 'jwt' } as never);
    seen.waiting.push(asked, { ...asked, uid: 'ap-2' });
    presence.value = 'waiting';
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { appId: 'web-investigator' }),
    ]);
    const balloon = el.querySelector('[data-balloon-approval]') as HTMLElement;
    expect(balloon.getAttribute('data-balloon-approval')).toBe('ap-1');
    expect(balloon.textContent).toContain('send_email');
    expect(balloon.textContent).toContain('Send anything: ask me first');
    expect(balloon.textContent).toContain('1 more');
    const button = (label: string) =>
      Array.from(balloon.querySelectorAll('button')).find(
        b => b.textContent === label,
      ) as HTMLButtonElement;
    await act(async () => button(ASSISTANT_WORDS.approve).click());
    await act(async () => button(ASSISTANT_WORDS.deny).click());
    expect(seen.approved).toEqual(['ap-1']);
    expect(seen.rejected).toEqual(['ap-1']);
  });

  it("is not another agent's, nor read signed out", async () => {
    seen.waiting.push({ ...asked, agent_id: 'other-app' });
    iamStore.setState({ token: 'jwt' } as never);
    presence.value = 'waiting';
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      configurePlugin(AgentAssistantPlugin, { appId: 'web-investigator' }),
    ]);
    expect(el.querySelector('[data-balloon-approval]')).toBeNull();
    expect(document.body.textContent).toContain(ASSISTANT_WORDS.waiting);
  });
});

describe("the Agent assistant's menu", () => {
  it("lists the plugins' entries, and switches the balloon's display", async () => {
    const chosen = vi.fn();
    const MenuPlugin = definePlugin({
      name: 'test-assistant-menu',
      contributes: [
        contribution(
          AgentAssistantMenu,
          { id: 'mine', label: 'Mine', onSelect: chosen },
          { id: 'mine' },
        ),
      ],
    });
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      MenuPlugin,
      configurePlugin(AgentAssistantPlugin, { balloon: 'current' }),
    ]);
    const open = async () => {
      await act(async () => {
        el.querySelector('[data-assistant-figure]')!.dispatchEvent(
          new MouseEvent('contextmenu', { bubbles: true, cancelable: true }),
        );
      });
    };
    const choose = async (id: string) => {
      await act(async () => {
        document
          .querySelector<HTMLElement>(`[data-assistant-menu-item="${id}"]`)
          ?.click();
      });
    };
    await open();
    await choose('mine');
    expect(chosen).toHaveBeenCalled();
    expect(
      el
        .querySelector('[data-assistant-balloon]')
        ?.getAttribute('data-assistant-balloon'),
    ).toBe('current');
    await open();
    await choose('balloon-history');
    expect(
      el
        .querySelector('[data-assistant-balloon]')
        ?.getAttribute('data-assistant-balloon'),
    ).toBe('history');
    await open();
    await choose('balloon-current');
    expect(
      el
        .querySelector('[data-assistant-balloon]')
        ?.getAttribute('data-assistant-balloon'),
    ).toBe('current');
  });
});

describe('the balloon’s history, from the chat’s conversation', () => {
  it('draws an assistant message as markdown: headings, lists, bold', async () => {
    const conversation = signal([
      { role: 'user' as const, text: 'What did you find?' },
      {
        role: 'assistant' as const,
        text: '# Findings\n\nThe **report** says:\n\n- one\n- two\n',
      },
    ]);
    const WithConversation = definePlugin({
      name: 'test-chat-turn-conversation',
      contributes: [
        contribution(
          AgentChatTurn,
          { id: 'turn', turn, conversation, presence },
          { id: 'turn' },
        ),
      ],
    });
    const el = await mount([
      AssistantCharactersPlugin,
      WithConversation,
      AgentAssistantPlugin,
    ]);
    const list = el.querySelector('[data-balloon-history-list]');
    expect(list).not.toBeNull();
    const assistant = list?.querySelector(
      '[data-chat-message="assistant"] [data-chat-markdown]',
    );
    expect(assistant?.querySelector('h1')?.textContent).toBe('Findings');
    // Streamdown draws bold as its own element, marked `strong`.
    expect(
      assistant?.querySelector('[data-streamdown="strong"]')?.textContent,
    ).toBe('report');
    expect(
      Array.from(assistant?.querySelectorAll('li') ?? []).map(
        item => item.textContent,
      ),
    ).toEqual(['one', 'two']);
    // The person's words stay as they wrote them.
    expect(
      list?.querySelector('[data-chat-message="user"]')?.textContent,
    ).toContain('What did you find?');
  });
});

describe('the way to the conversation on the page', () => {
  const words = CHAT_WORDS.en;

  it('stands above its own composer when the composer reaches its corner, never over it', () => {
    const view = { width: 1440, height: 1000 };
    // The composer clear of the corner: it stays in the corner.
    expect(
      cornerBottomAbove(
        [{ left: 16, right: 1424, top: 784, bottom: 880 }],
        view,
        88,
      ),
    ).toBe(24);
    // After the first message the composer moved down into the corner:
    // the character stands just above it, where it stepped aside before.
    expect(
      cornerBottomAbove(
        [{ left: 16, right: 1424, top: 820, bottom: 916 }],
        view,
        88,
      ),
    ).toBe(1000 - 820 + 8);
    // A composer on the left of the page leaves the corner alone.
    expect(
      cornerBottomAbove(
        [{ left: 16, right: 700, top: 820, bottom: 916 }],
        view,
        88,
      ),
    ).toBe(24);
  });

  it('hides its balloon with the ×, and stays on the page to be clicked again', async () => {
    const el = await mount([
      AssistantCharactersPlugin,
      TurnPlugin,
      AgentAssistantPlugin,
    ]);
    const stage = el.querySelector('[data-assistant-state]') as HTMLElement;
    await act(async () => {
      stage.dispatchEvent(
        new MouseEvent('mouseover', {
          bubbles: true,
          relatedTarget: document.body,
        }),
      );
    });
    expect(el.querySelector('[data-speech-balloon]')).not.toBeNull();
    expect(document.body.textContent).toContain(words.clickToWrite);
    const hide = el.querySelector(
      '[data-assistant-hide-balloon]',
    ) as HTMLElement;
    // Primer's IconButton names itself through its tooltip.
    const named =
      hide.getAttribute('aria-label') ??
      document.getElementById(hide.getAttribute('aria-labelledby') ?? '')
        ?.textContent;
    expect(named).toBe(words.hideBalloon);
    // No *Send away* menu behind the × while its balloon is up.
    expect(el.querySelector('[data-assistant-dismiss]')).toBeNull();
    await act(async () => hide.click());
    expect(el.querySelector('[data-speech-balloon]')).toBeNull();
    // Still there, not sent away.
    expect(el.querySelector('[data-assistant-figure]')).not.toBeNull();
    expect(window.localStorage.getItem(ASSISTANT_AWAY_KEY)).toBeNull();
    expect(window.sessionStorage.getItem(ASSISTANT_AWAY_KEY)).toBeNull();
  });
});

describe('the balloon holds the chat’s own composer', () => {
  const words = CHAT_WORDS.en;

  const read = async (file: File): Promise<GivenFile> => ({
    name: file.name,
    type: file.type,
    size: file.size,
    data_url: `data:${file.type};base64,eA==`,
  });

  /**
   * A chat lending its composer as the chat view does: one draft, one set
   * of attached files, one composer (the input-prompt plugin's view around
   * `InputPrompt`), mounted in the balloon's element while it is lent.
   */
  function lendingChat(options: { uploads?: AgentUploadsSpec | null } = {}) {
    const feed = createTurnFeed();
    const sent: { message: string; files: string[] }[] = [];
    const uploads =
      options.uploads === undefined ? DEFAULT_UPLOADS : options.uploads;
    function Chat(): React.JSX.Element {
      const [draft, setDraft] = React.useState('');
      const attachments = usePromptAttachments('Desk', uploads, read);
      const host = useSignalValue(feed.composer.host);
      const availability = useChatAvailability();
      React.useEffect(() => {
        feed.offerComposer(true);
        return () => feed.offerComposer(false);
      }, []);
      const composer: InputPromptProps = {
        input: draft,
        setInput: setDraft,
        isLoading: false,
        connectionConfirmed: !availability.disabled,
        disableInputPrompt: availability.disabled,
        placeholder:
          availability.disableReason ??
          (availability.disabled ? words.notReadyToWrite : 'Ask Desk…'),
        autoFocus: false,
        padding: 3,
        promptVariant: 'text',
        attachments,
        onSend: () => {
          sent.push({
            message: draft,
            files: (attachments?.take() ?? []).map(file => file.name),
          });
          setDraft('');
        },
        onStop: () => {},
        showTokenUsage: false,
        showModelSelector: false,
        showToolsMenu: false,
        showSkillsMenu: false,
        codemodeEnabled: false,
        isA2AProtocol: false,
        hasConfigData: true,
        hasSkillsData: true,
        ...(host ? { container: host } : {}),
      };
      return (
        <div data-test-chat="">
          <ComposerView
            workspace={{} as never}
            composer={composer}
            lent={
              host
                ? {
                    says: words.composerAway,
                    back: words.composerBack,
                    onBack: () => feed.composer.recall(),
                    inPlace: true,
                  }
                : undefined
            }
          />
        </div>
      );
    }
    const plugin = definePlugin({
      name: 'test-lending-chat',
      contributes: [
        contribution(
          AgentChatTurn,
          {
            id: 'turn',
            turn: feed.turn,
            conversation: feed.conversation,
            presence: feed.presence,
            composer: feed.composer,
          },
          { id: 'turn' },
        ),
      ],
      build: () => ({
        components: [
          { id: 'test-chat', slot: AgentSlots.root, Component: Chat },
        ],
      }),
    });
    return { feed, sent, plugin };
  }

  const balloonPrompt = () =>
    document.querySelector(
      '[data-speech-balloon] [data-balloon-prompt]',
    ) as HTMLElement | null;
  const boxIn = (where: Element | null) =>
    (where?.querySelector('[data-chat-composer] textarea') ??
      null) as HTMLTextAreaElement | null;
  const chatOf = (el: HTMLElement) =>
    el.querySelector('[data-test-chat]') as HTMLElement;
  const figureOf = (el: HTMLElement) =>
    el.querySelector('[data-assistant-figure]') as HTMLElement;

  async function type(box: HTMLTextAreaElement, text: string) {
    const setValue = Object.getOwnPropertyDescriptor(
      HTMLTextAreaElement.prototype,
      'value',
    )!.set!;
    await act(async () => {
      setValue.call(box, text);
      box.dispatchEvent(new Event('input', { bubbles: true }));
    });
  }

  async function attach(where: Element, files: File[]) {
    const input = where.querySelector(
      'input[data-prompt-attach]',
    ) as HTMLInputElement;
    Object.defineProperty(input, 'files', { value: files, configurable: true });
    await act(async () => {
      input.dispatchEvent(new Event('change', { bubbles: true }));
    });
  }

  const chipsIn = (where: Element | null) =>
    Array.from(
      where?.querySelectorAll('[data-file-chip] [data-file-name]') ?? [],
    ).map(chip => chip.textContent);

  it('a click opens the balloon with the chat’s composer in it — the attach control too — the caret in it, and the chat says where its composer went', async () => {
    const chat = lendingChat();
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    // In the chat until asked for.
    expect(boxIn(chatOf(el))).not.toBeNull();
    expect(chat.feed.composer.host.value).toBeNull();
    await act(async () => figureOf(el).click());
    const prompt = balloonPrompt();
    expect(prompt).not.toBeNull();
    expect(prompt!.getAttribute('aria-label')).toBe(words.writeToMe);
    expect(chat.feed.composer.host.value).toBe(prompt);
    // The composer itself, not a bare line: its box and its paper clip.
    const box = boxIn(prompt);
    expect(box).not.toBeNull();
    expect(prompt!.querySelector('input[data-prompt-attach]')).not.toBeNull();
    expect(prompt!.querySelector('input[type="text"]')).toBeNull();
    expect(document.activeElement).toBe(box);
    // One composer on the page: the chat says where it went.
    expect(
      document.querySelectorAll('[data-chat-composer] textarea'),
    ).toHaveLength(1);
    expect(boxIn(chatOf(el))).toBeNull();
    const away = chatOf(el).querySelector('[data-chat-composer-lent]');
    expect(away?.textContent).toContain(words.composerAway);
    expect(away?.textContent).toContain(words.composerBack);
  });

  it('holds no composer while only hovered: the chat keeps it until a click', async () => {
    const chat = lendingChat();
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    const stage = el.querySelector('[data-assistant-state]') as HTMLElement;
    await act(async () => {
      stage.dispatchEvent(
        new MouseEvent('mouseover', {
          bubbles: true,
          relatedTarget: document.body,
        }),
      );
    });
    expect(el.querySelector('[data-speech-balloon]')).not.toBeNull();
    expect(document.body.textContent).toContain(words.clickToWrite);
    expect(balloonPrompt()).toBeNull();
    expect(boxIn(chatOf(el))).not.toBeNull();
  });

  it('sends through the chat’s own send, with the files attached in the balloon; the draft and the files are the chat’s', async () => {
    const chat = lendingChat();
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    // Begun in the chat: the words follow the composer into the balloon.
    await type(boxIn(chatOf(el))!, 'Book this');
    await act(async () => figureOf(el).click());
    const prompt = balloonPrompt()!;
    expect(boxIn(prompt)!.value).toBe('Book this');
    await attach(prompt, [
      new File(['x'], 'invoice.pdf', { type: 'application/pdf' }),
    ]);
    expect(chipsIn(prompt)).toEqual(['invoice.pdf']);
    await type(boxIn(prompt)!, 'Book this invoice');
    await act(async () => {
      boxIn(prompt)!.dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Enter',
          bubbles: true,
          cancelable: true,
        }),
      );
    });
    expect(chat.sent).toEqual([
      { message: 'Book this invoice', files: ['invoice.pdf'] },
    ]);
    // Still open, emptied, for what comes next.
    expect(boxIn(balloonPrompt())!.value).toBe('');
    expect(chipsIn(balloonPrompt())).toEqual([]);
  });

  it('gives the composer back to the chat, with what it holds, on Escape, on a second click, and when the chat asks for it', async () => {
    const chat = lendingChat();
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    const figure = figureOf(el);
    await act(async () => figure.click());
    await attach(balloonPrompt()!, [
      new File(['x'], 'ledger.csv', { type: 'text/csv' }),
    ]);
    await type(boxIn(balloonPrompt())!, 'Half written');
    // Escape, heard on the balloon's element.
    await act(async () => {
      boxIn(balloonPrompt())!.dispatchEvent(
        new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }),
      );
    });
    expect(balloonPrompt()).toBeNull();
    expect(chat.feed.composer.host.value).toBeNull();
    expect(boxIn(chatOf(el))!.value).toBe('Half written');
    expect(chipsIn(chatOf(el))).toEqual(['ledger.csv']);
    expect(chatOf(el).querySelector('[data-chat-composer-lent]')).toBeNull();
    // A click opens it again; another puts it away.
    await act(async () => figure.click());
    expect(boxIn(balloonPrompt())!.value).toBe('Half written');
    await act(async () => figure.click());
    expect(balloonPrompt()).toBeNull();
    expect(boxIn(chatOf(el))).not.toBeNull();
    // *Write here*, in the chat: the balloon closes.
    await act(async () => figure.click());
    expect(boxIn(balloonPrompt())).not.toBeNull();
    const back = Array.from(chatOf(el).querySelectorAll('button')).find(
      each => each.textContent === words.composerBack,
    )!;
    await act(async () => back.click());
    expect(balloonPrompt()).toBeNull();
    expect(boxIn(chatOf(el))!.value).toBe('Half written');
  });

  it('an Escape the composer took for itself (a menu of its own) leaves the balloon open', async () => {
    const chat = lendingChat();
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    await act(async () => figureOf(el).click());
    const box = boxIn(balloonPrompt())!;
    box.addEventListener('keydown', event => event.preventDefault(), {
      once: true,
    });
    await act(async () => {
      box.dispatchEvent(
        new KeyboardEvent('keydown', {
          key: 'Escape',
          bubbles: true,
          cancelable: true,
        }),
      );
    });
    expect(balloonPrompt()).not.toBeNull();
  });

  it('offers no attach control where the chat cannot carry a file', async () => {
    const chat = lendingChat({ uploads: null });
    const el = await mount([
      AssistantCharactersPlugin,
      chat.plugin,
      AgentAssistantPlugin,
    ]);
    await act(async () => figureOf(el).click());
    expect(boxIn(balloonPrompt())).not.toBeNull();
    expect(
      balloonPrompt()!.querySelector('input[data-prompt-attach]'),
    ).toBeNull();
  });

  it('is disabled, and says so as the composer does, while the conversation cannot take words yet', async () => {
    const chat = lendingChat();
    const el = await mount(
      [AssistantCharactersPlugin, chat.plugin, AgentAssistantPlugin],
      undefined,
      { disabled: true },
    );
    await act(async () => figureOf(el).click());
    const box = boxIn(balloonPrompt())!;
    expect(box.disabled).toBe(true);
    expect(box.getAttribute('placeholder')).toBe(words.notReadyToWrite);
    expect(chat.sent).toEqual([]);
  });

  it('is disabled with its host’s reason while its host switched the conversation off (an agent paused)', async () => {
    const chat = lendingChat();
    const reason = 'Paused: deploy it again to write to it.';
    const el = await mount(
      [AssistantCharactersPlugin, chat.plugin, AgentAssistantPlugin],
      undefined,
      { disabled: true, disableReason: reason },
    );
    await act(async () => figureOf(el).click());
    const box = boxIn(balloonPrompt())!;
    expect(box.disabled).toBe(true);
    expect(box.getAttribute('placeholder')).toBe(reason);
  });

  it('with no composer to borrow, a click puts the caret in its own workspace’s composer, not another chat’s, and opens no prompt', async () => {
    const composerOf = () => {
      const composer = document.createElement('div');
      composer.setAttribute('data-chat-composer', '');
      const box = document.createElement('textarea');
      composer.appendChild(box);
      return { composer, box };
    };
    const other = composerOf();
    document.body.prepend(other.composer);
    // A workspace to send to is not a composer: nothing is borrowed.
    const el = await mount(
      [AssistantCharactersPlugin, TurnPlugin, AgentAssistantPlugin],
      { submit: async () => ({ handled: true }) },
    );
    const own = composerOf();
    el.appendChild(own.composer);
    try {
      await act(async () => figureOf(el).click());
      expect(document.activeElement).toBe(own.box);
      expect(balloonPrompt()).toBeNull();
    } finally {
      other.composer.remove();
      own.composer.remove();
    }
  });
});
