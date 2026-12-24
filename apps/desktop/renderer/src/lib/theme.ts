import { useEffect, useSyncExternalStore } from "react";
import type { Settings } from "./types";

const dark = window.matchMedia("(prefers-color-scheme: dark)");
const subscribe = (changed: () => void): (() => void) => {
  dark.addEventListener("change", changed);
  return () => dark.removeEventListener("change", changed);
};

/** Resolves a colour of the theme to #rrggbb for the window frame, which does not know CSS. */
function hex(variable: string): string {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 1;
  const context = canvas.getContext("2d")!;
  context.fillStyle = getComputedStyle(document.documentElement).getPropertyValue(variable);
  context.fillRect(0, 0, 1, 1);
  return `#${[...context.getImageData(0, 0, 1, 1).data.slice(0, 3)].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

export function useTheme(appearance: Settings["appearance"] | undefined): void {
  const systemDark = useSyncExternalStore(subscribe, () => dark.matches);
  const { theme = "system", accent = "safelight", reduce_motion: calm = false } = appearance ?? {};
  useEffect(() => {
    const root = document.documentElement;
    root.dataset["theme"] = theme === "system" ? (systemDark ? "dark" : "light") : theme;
    root.dataset["accent"] = accent;
    root.dataset["reduceMotion"] = String(calm);
    void window.memento.setTheme(theme, { background: hex("--panel"), symbols: hex("--ink-2") });
  }, [theme, accent, calm, systemDark]);
}
