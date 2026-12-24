/** What the sandboxed interface may ask the desktop shell to do. Implemented in preload.ts. */

export type BackendState =
  | { state: "starting" }
  | { state: "ready" }
  | { state: "failed"; code: string; message: string; log: string }
  | { state: "stopped" };

export interface PickOptions {
  title: string;
  kind: "media" | "folder" | "file";
}

export interface MementoBridge {
  platform: "linux" | "win32" | "darwin";
  version: string;
  backend: {
    current: () => Promise<BackendState>;
    restart: () => Promise<void>;
    onChange: (listener: (state: BackendState) => void) => () => void;
  };
  /** Absolute paths chosen by the user, empty when cancelled. */
  pick: (options: PickOptions) => Promise<string[]>;
  /** Absolute path of a dropped file or folder. */
  pathOf: (file: File) => string;
  reveal: (path: string) => Promise<boolean>;
  openExternal: (url: string) => Promise<boolean>;
  copy: (text: string) => Promise<void>;
  openLogs: () => Promise<void>;
  setTheme: (theme: "system" | "light" | "dark", colors: { background: string; symbols: string }) => Promise<void>;
  licenses: () => Promise<string>;
}

declare global {
  interface Window {
    memento: MementoBridge;
  }
}
