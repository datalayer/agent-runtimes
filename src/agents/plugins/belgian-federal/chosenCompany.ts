/*
 * Copyright (c) 2025-2026 Datalayer, Inc.
 * Distributed under the terms of the Modified BSD License.
 */

/**
 * The company the person chose in the picker, for the page: the chat's
 * title bar shows it and the services panel says which services it opens.
 * Kept in the page only — the agent is told by the person's turn — and gone
 * when the conversation starts over.
 *
 * @module agents/plugins/belgian-federal/chosenCompany
 */

export type ChosenCompany = {
  uid: string;
  handle: string;
  name: string;
  /** `0403170701`. */
  enterprise_number: string;
  /** `0403.170.701`. */
  formatted: string;
  /** `BE0403170701`. */
  vat_number: string;
};

export class ChosenCompanyStore {
  private chosen: ChosenCompany | null = null;
  private listeners = new Set<() => void>();

  get = (): ChosenCompany | null => this.chosen;

  choose(company: ChosenCompany): void {
    this.chosen = company;
    this.tell();
  }

  clear(): void {
    if (this.chosen) {
      this.chosen = null;
      this.tell();
    }
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };

  private tell(): void {
    this.listeners.forEach(listener => listener());
  }
}

/** The page's chosen company. */
export const CHOSEN_COMPANY = new ChosenCompanyStore();
