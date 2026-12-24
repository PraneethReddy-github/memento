import { create } from "zustand";
import type { BackendState, PickOptions } from "../../../electron/bridge";

/** Whether Memento runs as a server in a container and this page is open in an ordinary browser. */
export const inBrowser = !("memento" in window);

const listeners = new Set<(state: BackendState) => void>();

async function ask<T>(path: string, body?: unknown): Promise<T> {
  const answer = await fetch(path, {
    ...(body === undefined
      ? {}
      : { method: "POST", body: JSON.stringify(body), headers: { "content-type": "application/json" } }),
  });
  const content = (await answer.json().catch(() => null)) as (T & { error?: { message: string } }) | null;
  if (!answer.ok || !content) throw new Error(content?.error?.message ?? "Memento does not answer.");
  return content;
}

/** Choosing a password, signing in and changing the password all answer with the new state. */
export async function authenticate(path: "setup" | "sign-in" | "password", body: unknown): Promise<void> {
  const state = await ask<BackendState>(`/auth/${path}`, body);
  for (const listener of listeners) listener(state);
}

export async function signOut(): Promise<void> {
  await ask("/auth/sign-out", {});
  location.reload();
}

/** Folders shared with the container are chosen in a dialog of ours: see FolderPicker. */
export const usePicker = create<{ open: (PickOptions & { done: (paths: string[]) => void }) | null }>(() => ({
  open: null,
}));

if (inBrowser)
  window.memento = {
    platform: "web",
    version: "",
    backend: {
      current: () =>
        ask<BackendState>("/auth/state").catch(async () => {
          await new Promise((done) => setTimeout(done, 1500));
          return window.memento.backend.current();
        }),
      restart: async () => {
        await ask("/auth/restart", {});
        location.reload();
      },
      onChange: (listener) => {
        listeners.add(listener);
        return () => listeners.delete(listener);
      },
    },
    pick: (options) =>
      new Promise((resolve) =>
        usePicker.setState({
          open: {
            ...options,
            done: (paths) => {
              usePicker.setState({ open: null });
              resolve(paths);
            },
          },
        }),
      ),
    // A browser does not tell where a file is, so dropped files are sent instead: see lib/send.
    pathOf: () => "",
    reveal: () => Promise.resolve(false),
    openExternal: (url) => Promise.resolve(window.open(url, "_blank", "noopener") !== null),
    copy: (text) => navigator.clipboard.writeText(text),
    openLogs: () => {
      window.open("/log", "_blank", "noopener");
      return Promise.resolve();
    },
    setTheme: () => Promise.resolve(),
    licenses: () => fetch("/licences").then((answer) => answer.text()),
  };
