/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * Where spaces come from.
 *
 * The browser draws spaces and the artifacts in them; a source says what
 * they are, who is signed in, and how an artifact's content is read and
 * written. The Datalayer source (`datalayer.ts`) is the one the plugin
 * ships with; a test, or a host with spaces of its own, hands in another.
 *
 * @module agents/plugins/spaces/source
 */

import type { ComponentType } from 'react';
import type { ArtifactContent } from '@datalayer/reactor';

/** A space: a place artifacts are kept and shared. */
export type Space = {
  id: string;
  name: string;
  /** A short, address-safe name. */
  handle?: string;
  description?: string;
  /** Its kind, as the platform says it (`default`, `course`…). */
  variant?: string;
  /** Whether anybody may read it. */
  public?: boolean;
};

/** An artifact of a space, as the browser lists it. */
export type SpaceArtifact = {
  id: string;
  /** `deck`, `document`, `notebook`, `spreadsheet`, `cell`… */
  type: string;
  name: string;
  description?: string;
  /** When it last changed, as an ISO date. */
  modified?: string;
  /** The space it is in; empty when the record does not say. */
  spaceId: string;
};

/** An artifact read whole: its record and its content, none when it holds nothing yet. */
export type FetchedArtifact = {
  artifact: SpaceArtifact;
  content: unknown;
};

/** Who is signed in to the source. */
export type SpacesSession = {
  signedIn: boolean;
  /** Their handle, for the line that says who is browsing. */
  handle?: string;
};

/** What the sign-in form is handed. */
export type SpacesSignInProps = {
  /** Called once somebody is signed in. */
  onSignedIn: () => void;
};

export type SpacesSource = {
  /** The source's id: the `source` of every artifact it hands an opener. */
  id: string;
  /** What a person calls it: `Datalayer`. */
  name: string;
  /** Who is signed in, now. */
  session: () => SpacesSession;
  /** Told whenever somebody signs in or out. Returns the unsubscribe. */
  subscribe: (listener: () => void) => () => void;
  signOut: () => void;
  /** The form that signs somebody in. */
  SignIn: ComponentType<SpacesSignInProps>;
  /** The signed-in person's spaces. */
  listSpaces: () => Promise<Space[]>;
  /** The artifacts of one space. */
  listArtifacts: (spaceId: string) => Promise<SpaceArtifact[]>;
  /** An artifact by its id and type: its record and its content, in one read. */
  fetchArtifact: (id: string, type: string) => Promise<FetchedArtifact>;
  /** How an artifact's content is read, and written back when it can be. */
  content: (artifact: SpaceArtifact) => ArtifactContent;
};

/**
 * A source that cannot do what it was asked, in a sentence a person or an
 * agent reads as it is: no address for the spaces, a type it does not read.
 */
export class SpacesRefusal extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'SpacesRefusal';
  }
}

/** Raised by a source when it was refused for want of a session: the browser asks to sign in again. */
export class SignedOutError extends SpacesRefusal {
  constructor(message = 'Your session has ended: sign in again.') {
    super(message);
    this.name = 'SignedOutError';
  }
}
