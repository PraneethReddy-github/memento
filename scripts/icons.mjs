// Renders the raster icons of the desktop app and the participant portal from one SVG source.
import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const portal = `${import.meta.dirname}/../apps/portal/public`;
const source = readFileSync(`${portal}/icon.svg`, "utf8");
// Home screens round the corners themselves, so these versions fill the whole square.
const square = source.replace('<rect x="1" y="1" width="22" height="22" rx="5"', '<rect width="24" height="24"');

const browser = await chromium.launch();
for (const [svg, size, path] of [
  [source, 1024, `${import.meta.dirname}/../apps/desktop/build/icon.png`],
  [source, 192, `${portal}/icon-192.png`],
  [source, 512, `${portal}/icon-512.png`],
  [square, 180, `${portal}/icon-180.png`],
  [square, 512, `${portal}/icon-maskable.png`],
]) {
  const page = await browser.newPage({ viewport: { width: size, height: size } });
  await page.setContent(`<body style="margin:0;background:transparent">${svg}`);
  await page.addStyleTag({ content: "svg{display:block;width:100vw;height:100vh}" });
  await page.screenshot({ path, omitBackground: true });
  await page.close();
}
await browser.close();
