import { create } from "zustand";
import { persist } from "zustand/middleware";

interface Preferences {
  /** Event the whole interface is limited to; null shows every event. */
  eventId: string | null;
  thumb: number;
  layout: "natural" | "square" | "list";
  inspector: boolean;
  sidebar: boolean;
  set: (values: Partial<Omit<Preferences, "set">>) => void;
}

/** View preferences of this computer. Everything that matters for participants lives in the backend. */
export const usePreferences = create<Preferences>()(
  persist(
    (set) => ({
      eventId: null,
      thumb: 190,
      layout: "natural",
      inspector: true,
      sidebar: true,
      set: (values) => set(values),
    }),
    { name: "memento-view" },
  ),
);

interface Dialogs {
  open:
    | { kind: "create-event" }
    | { kind: "import"; paths?: string[]; files?: File[]; eventId?: string }
    | { kind: "commands" }
    | null;
  show: (dialog: Dialogs["open"]) => void;
}

/** Dialogs that can be opened from anywhere. */
export const useDialogs = create<Dialogs>()((set) => ({ open: null, show: (open) => set({ open }) }));
