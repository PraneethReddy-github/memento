import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css = readFileSync(`${import.meta.dirname}/theme.css`, "utf8");

function tokens(selector: string): Record<string, string> {
  const start = css.indexOf(`${selector} {`);
  if (start < 0) throw new Error(`${selector} is not in theme.css`);
  const block = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries([...block.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1]!, m[2]!]));
}

/** Relative luminance of an opaque oklch() colour, as WCAG defines it. */
function luminance(color: string): number {
  const [l, c, h] = /oklch\(([\d.]+) ([\d.]+) ([\d.]+)\)/.exec(color)!.slice(1).map(Number) as [number, number, number];
  const a = c * Math.cos((h * Math.PI) / 180);
  const b = c * Math.sin((h * Math.PI) / 180);
  const L = (l + 0.3963377774 * a + 0.2158037573 * b) ** 3;
  const M = (l - 0.1055613458 * a - 0.0638541728 * b) ** 3;
  const S = (l - 0.0894841775 * a - 1.291485548 * b) ** 3;
  const clip = (v: number): number => Math.min(1, Math.max(0, v));
  const red = clip(4.0767416621 * L - 3.3077115913 * M + 0.2309699292 * S);
  const green = clip(-1.2684380046 * L + 2.6097574011 * M - 0.3413193965 * S);
  const blue = clip(-0.0041960863 * L - 0.7034186147 * M + 1.707614701 * S);
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}

const light = tokens(":root");
const dark = { ...light, ...tokens('[data-theme="dark"]') };
const accents = ["amber", "moss", "teal", "cobalt", "plum", "graphite"];
const themes: [string, Record<string, string>][] = [
  ["light safelight", light],
  ["dark safelight", dark],
  ...accents.flatMap((name): [string, Record<string, string>][] => [
    [`light ${name}`, { ...light, ...tokens(`  [data-accent="${name}"]`) }],
    [`dark ${name}`, { ...dark, ...tokens(`[data-theme="dark"][data-accent="${name}"]`) }],
  ]),
];

describe.each(themes)("%s", (_, theme) => {
  it("keeps all text readable (WCAG AA)", () => {
    const poor: string[] = [];
    for (const text of ["ink", "ink-2", "ink-3", "accent-text", "good", "warn", "bad"])
      for (const surface of ["canvas", "panel", "raised", "inset"]) {
        const value = contrast(theme[text]!, theme[surface]!);
        if (value < 4.5) poor.push(`${text} on ${surface}: ${value.toFixed(2)}`);
      }
    const button = contrast(theme["accent-ink"]!, theme.accent!);
    if (button < 4.5) poor.push(`accent-ink on accent: ${button.toFixed(2)}`);
    expect(poor).toEqual([]);
  });
});
