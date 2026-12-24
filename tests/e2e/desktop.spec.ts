import AxeBuilder from "@axe-core/playwright";
import { _electron, chromium, type ElectronApplication, type Page } from "@playwright/test";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { expect, makeMedia, python, root, test, until } from "./service.ts";

// One story from the first start to a guest who sees a shared collection, in the real app with its real service.
test.describe.configure({ mode: "serial" });

const folder = mkdtempSync(join(tmpdir(), "memento-app-"));
const media = join(folder, "media");
let app: ElectronApplication;
let page: Page;
const problems: string[] = [];

async function launch(): Promise<void> {
  app = await _electron.launch({
    // Inside containers Chromium's sandbox is not available to root; everywhere else it stays on.
    args: [...(process.getuid?.() === 0 ? ["--no-sandbox"] : []), join(root, "apps/desktop")],
    env: {
      ...(process.env as Record<string, string>),
      MEMENTO_DATA: join(folder, "data"),
      MEMENTO_USER_DATA: join(folder, "profile"),
      MEMENTO_PYTHON: python,
    },
  });
  await app.evaluate(({ session }) => {
    const seen: string[] = ((globalThis as { outside?: string[] }).outside = []);
    session.defaultSession.webRequest.onBeforeRequest(({ url }, done) => {
      if (/^(https?|wss?):/.test(url)) seen.push(url);
      done({});
    });
  });
  page = await app.firstWindow();
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    // The selection asks for a thumbnail of the damaged file, which has none.
    if (/status of 404 .*\/thumb$/.test(`${message.text()} ${message.location().url}`)) return;
    if (message.type() === "error") problems.push(`${message.text()} ${message.location().url}`);
  });
}

const tab = (name: RegExp): Promise<void> =>
  page.getByRole("navigation", { name: "Sections" }).getByRole("button", { name }).click();
const open = async (name: string): Promise<void> => {
  await page.getByRole("navigation", { name: "Main" }).getByRole("link", { name }).click();
};

async function accessible(): Promise<void> {
  await page.waitForTimeout(350);
  // The legacy mode is needed because Electron cannot open the extra window axe would use.
  const { violations } = await new AxeBuilder({ page })
    .setLegacyMode()
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.beforeAll(async () => {
  makeMedia(media);
  await launch();
});
test.afterAll(async () => {
  await app.close();
  rmSync(folder, { recursive: true, force: true });
});
test.afterEach(() => expect(problems.splice(0)).toEqual([]));

test("the first start leads to the first event", async () => {
  await expect(page.getByText("personal memories together, effortlessly.")).toBeVisible({ timeout: 30_000 });
  await accessible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Video conversion")).toBeVisible();
  await expect(page.getByText("Checking…")).toHaveCount(0);
  await accessible();
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("What Memento may recognise")).toBeVisible();
  await accessible();
  await page.getByRole("button", { name: "Create the first event" }).click();
  await page.getByLabel("Name").fill("Lake weekend");
  await page.getByRole("button", { name: "Create event" }).click();
  // The app continues with the obvious next step for the new event.
  await expect(page.getByRole("dialog", { name: "Add photos and videos" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Event: Lake weekend. Change" })).toBeAttached();
  await accessible();
});

test("a folder is imported, and the broken file is reported", async () => {
  await app.evaluate(({ dialog }, path) => {
    dialog.showOpenDialog = () => Promise.resolve({ canceled: false, filePaths: [path] });
  }, media);
  await page.getByRole("button", { name: "Choose folders…" }).click();
  await page.getByRole("button", { name: "Start import" }).click();
  await open("Media library");
  await expect(page.getByRole("list", { name: "Media" }).getByRole("listitem")).toHaveCount(11, { timeout: 30_000 });
  await open("Processing queue");
  await tab(/^Imports/);
  await expect(page.getByText(/11 added/)).toBeVisible();
  await tab(/^Failed/);
  await expect(page.getByText("broken.jpg").first()).toBeVisible();
});

test("every page opens and is accessible", async () => {
  for (const name of [
    "Overview",
    "Events",
    "Media library",
    "People",
    "Collections",
    "Uploads",
    "Processing queue",
    "Sharing and hosting",
    "Activity",
    "Settings",
  ]) {
    await open(name);
    await test.step(name, accessible);
  }
  await open("Media library");
  await page.getByRole("list", { name: "Media" }).getByRole("listitem").nth(2).click();
  await test.step("details", accessible);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toBeVisible();
  await test.step("full screen", accessible);
  await page.keyboard.press("Escape");
  await open("Events");
  await page.getByRole("link", { name: /Lake weekend/ }).click();
  await test.step("event", accessible);
});

test("dark mode is accessible too", async () => {
  await open("Settings");
  await page.getByText("Dark", { exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  for (const name of ["Settings", "Media library", "Sharing and hosting", "Overview"]) {
    await open(name);
    await test.step(name, accessible);
  }
});

test("a guest joins, is let in and sees what was shared", async () => {
  await open("Media library");
  await page.getByRole("list", { name: "Media" }).getByRole("listitem").first().click();
  await page.keyboard.press("Control+a");
  await expect(page.getByRole("heading", { name: "11 items selected" })).toBeVisible();

  await open("Collections");
  await page.getByRole("button", { name: "New collection" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("The best");
  await page.getByText("By hand").click();
  await page.getByRole("button", { name: "Create collection" }).click();
  await open("Media library");
  await page.getByRole("list", { name: "Media" }).getByRole("listitem").nth(4).click({ button: "right" });
  await page.getByRole("menuitem", { name: /collection/i }).hover();
  await page.getByRole("menuitem", { name: "The best" }).click();
  await open("Collections");
  await page.getByRole("link", { name: /The best/ }).click();
  await page.getByRole("button", { name: "Who can see it" }).click();
  await page.getByText("All participants").click();
  await page.getByRole("button", { name: "Share 1 item" }).click();

  await open("Sharing and hosting");
  await page.getByLabel("Port").fill(String(20_000 + (process.pid % 20_000)));
  await page.getByLabel("Port").press("Enter");
  await page.getByRole("button", { name: "Start sharing" }).click();
  await expect(page.getByText("The server answers on this computer.")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("button", { name: "New invitation" }).click();
  await page.getByRole("button", { name: "Create link" }).click();
  await page.getByRole("button", { name: "Copy link" }).last().click();
  const link = await until(async () => {
    const text = await app.evaluate(({ clipboard }) => clipboard.readText());
    return text.includes("/join#") && text;
  }, "the link");
  await page.keyboard.press("Escape");

  const browser = await chromium.launch();
  const guest = await browser.newPage();
  await guest.goto(link);
  await guest.getByLabel("Your name").fill("Priya");
  await guest.getByRole("button", { name: "Accept and join" }).click();
  await expect(guest.getByRole("heading", { name: "Hello Priya, almost there" })).toBeVisible();
  await open("People");
  await tab(/^Participants/);
  await page.getByRole("button", { name: "Let in" }).click();
  await expect(guest.getByRole("link", { name: /The best/ })).toBeVisible({ timeout: 15_000 });
  await browser.close();

  await open("Sharing and hosting");
  await page.getByRole("button", { name: "Stop sharing" }).click();
  await expect(page.getByRole("button", { name: "Start sharing" })).toBeVisible();
});

test("everything is still there after a restart, and nothing contacted the internet", async () => {
  const outside = await app.evaluate(() => (globalThis as { outside?: string[] }).outside);
  expect(outside).toEqual([]);
  expect(problems.splice(0)).toEqual([]);
  await app.close();
  // Closing cuts the open event stream, which the page reports on its way out.
  problems.length = 0;
  await launch();
  await open("Media library");
  await expect(page.getByRole("list", { name: "Media" }).getByRole("listitem")).toHaveCount(11, { timeout: 30_000 });
  await open("Collections");
  await expect(page.getByRole("link", { name: /The best/ })).toBeVisible();
});
