/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The room of a shared document, from its door: what a host hands
 * `EphemeralDocument` as its `collaboration`.
 *
 * A door answers where a document's room is and what the caller may do in
 * it: `GET <door>` → `{endpoint, kind, token, access}`. The room construct
 * is the one of `@datalayer/docs` (`fetchDocRoomDoor`, `doorRoomOptions`);
 * this hook only holds its answer for as long as the document is shown.
 *
 * What it costs: the door is asked once when the document opens, and again
 * by the room only when its token has to be renewed. A render, an edit, a
 * new sign-in token or another name for the person ask nothing and rejoin
 * nothing.
 *
 * Only the room module of `@datalayer/docs` is imported here: it loads no
 * editor and no CRDT, so a host may call this hook outside the lazy
 * document.
 *
 * @module chat/document/useDocumentRoom
 */

import { useEffect, useMemo, useRef, useState } from 'react';
import {
  doorRoomOptions,
  fetchDocRoomDoor,
  type DocRoomUser,
} from '@datalayer/docs/lib/collaboration/room';
import type { EphemeralDocumentCollaboration } from './EphemeralDocument';

export interface DocumentRoomRequest {
  /**
   * The door of the document's room, e.g.
   * `https://…/api/spacer/v1/sync/document/<uid>`.
   */
  doorUrl: string;
  /** The document's id: the room's id. */
  id: string;
  /** Who the person is in the room. */
  user: DocRoomUser;
  /** The token the door admits the person with, read each time it is asked. */
  bearer?: () => string | undefined;
}

/**
 * @param request The document to share, or nothing for a document edited alone.
 * @returns Nothing without a request; else the document's id at once, its
 * room once the door answered, or what the door said when it refused.
 */
export function useDocumentRoom(
  request: DocumentRoomRequest | null | undefined,
): EphemeralDocumentCollaboration | undefined {
  const doorUrl = request?.doorUrl;
  const id = request?.id;
  const userId = request?.user.id;
  // Read when the door is asked, never followed.
  const latest = useRef(request);
  latest.current = request;
  const key = doorUrl && id && userId ? `${doorUrl}\n${id}\n${userId}` : '';
  const [answer, setAnswer] = useState<{
    key: string;
    value: EphemeralDocumentCollaboration;
  }>();
  useEffect(() => {
    const asked = latest.current;
    if (!key || !asked) {
      return;
    }
    let current = true;
    const door = () => {
      const bearer = latest.current?.bearer?.();
      return fetchDocRoomDoor(
        asked.doorUrl,
        bearer ? { headers: { Authorization: `Bearer ${bearer}` } } : undefined,
      );
    };
    doorRoomOptions(door, asked.id, asked.user).then(
      room => {
        if (current) {
          setAnswer({ key, value: { id: asked.id, room } });
        }
      },
      (error: unknown) => {
        if (current) {
          setAnswer({
            key,
            value: {
              id: asked.id,
              error: error instanceof Error ? error.message : String(error),
            },
          });
        }
      },
    );
    return () => {
      current = false;
    };
  }, [key]);
  return useMemo(() => {
    if (!key || !id) {
      return undefined;
    }
    // What was answered for another document or person is not this room's.
    return answer && answer.key === key ? answer.value : { id };
  }, [key, id, answer]);
}

export default useDocumentRoom;
