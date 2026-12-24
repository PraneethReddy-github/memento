import AxeBuilder from "@axe-core/playwright";
import { type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import { chmodSync, cpSync, mkdirSync, mkdtempSync, readdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { enter, expect, makeMedia, python, root, test } from "./service.ts";

// The host's browser and the server of the container. With MEMENTO_IMAGE=memento the real image runs, with the same
// restrictions as in compose.yaml. Otherwise the server runs directly, which needs no Docker.
test.describe.configure({ mode: "serial" });

const image = process.env.MEMENTO_IMAGE;
const folder = mkdtempSync(join(tmpdir(), "memento-server-"));
const shared = image ? "/photos" : join(folder, "photos");
const backups = image ? "/backups" : join(folder, "backups");
const password = "correct horse battery";
const name = `memento-test-${process.pid}`;
const base = "http://localhost:8480";

let server: ChildProcess;
let output = "";
let page: Page;
const problems: string[] = [];

async function start(): Promise<void> {
  output = "";
  if (image) {
    const limits =
      "--read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true --pids-limit 512 --init";
    const mounts = ["-v", `${name}:/data`, "-v", `${folder}/photos:/photos:ro`, "-v", `${folder}/backups:/backups`];
    const ports = ["-p", "127.0.0.1:8480:8480", "-p", "8420:8420"];
    server = spawn("docker", ["run", "--rm", "--name", name, ...limits.split(" "), ...ports, ...mounts, image]);
  } else {
    server = spawn(python, ["-m", "memento.server"], {
      cwd: join(root, "backend"),
      env: {
        ...process.env,
        MEMENTO_DATA: join(folder, "data"),
        MEMENTO_WEB: join(root, "apps/desktop/dist/renderer"),
        MEMENTO_PORTAL: join(root, "apps/portal/dist"),
        MEMENTO_FOLDERS: `${shared}:${backups}`,
      },
    });
  }
  server.stdout!.on("data", (text: Buffer) => (output += text.toString()));
  server.stderr!.on("data", (text: Buffer) => (output += text.toString()));
  await expect.poll(() => output, { timeout: 20_000 }).toContain(`Open ${base}`);
  await expect
    .poll(() =>
      fetch(base).then(
        (a) => a.status,
        () => 0,
      ),
    )
    .toBe(200);
}

async function stop(): Promise<void> {
  const ended = new Promise((done) => server.once("exit", done));
  if (image) spawnSync("docker", ["stop", name]);
  else server.kill("SIGTERM");
  await ended;
}

const open = (link: string): Promise<void> =>
  page.getByRole("navigation", { name: "Main" }).getByRole("link", { name: link }).click();

async function accessible(): Promise<void> {
  await page.waitForTimeout(350);
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect.soft(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

test.beforeAll(async ({ browser }) => {
  makeMedia(join(folder, "device"));
  mkdirSync(join(folder, "photos"));
  mkdirSync(join(folder, "backups"));
  chmodSync(join(folder, "backups"), 0o777);
  cpSync(join(folder, "device/hill-0.jpg"), join(folder, "photos/day one/hill-0.jpg"));
  await start();
  const context = await browser.newContext({ viewport: { width: 1280, height: 860 } });
  await context.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  page = await context.newPage();
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    // Refusals and the restart are part of the story.
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource"))
      problems.push(message.text());
  });
});
test.afterAll(async () => {
  await stop();
  if (image) spawnSync("docker", ["volume", "rm", name]);
  rmSync(folder, { recursive: true, force: true });
});
test.afterEach(() => expect(problems.splice(0)).toEqual([]));

test("the link from the log leads to a password and the first event", async () => {
  await page.goto(base);
  await expect(page.getByLabel("Setup code")).toBeVisible();
  await page.goto("about:blank");
  await page.goto(/http\S+#setup=\S+/.exec(output)![0]);
  await expect(page.getByLabel("Setup code")).toHaveCount(0);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Repeat the password").fill(`${password}!`);
  await expect(page.getByText("The passwords are different.")).toBeVisible();
  await accessible();
  await page.getByLabel("Repeat the password").fill(password);
  await page.getByRole("button", { name: "Continue" }).click();

  await expect(page.getByText("personal memories together, effortlessly.")).toBeVisible();
  expect(page.url()).not.toContain("setup");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("Only your password opens the key.")).toBeVisible();
  await expect(page.getByText(/^FFmpeg \d/)).toBeVisible();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByRole("button", { name: "Create the first event" }).click();
  await page.getByLabel("Name").fill("Lake weekend");
  await page.getByRole("button", { name: "Create event" }).click();
  await expect(page.getByRole("dialog", { name: "Add photos and videos" })).toBeVisible();
});

test("a folder of this device is sent, and a folder on the server is imported", async () => {
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Choose a folder…" }).click();
  await (await chooser).setFiles(join(folder, "device"));
  await expect(page.getByText(/^12 files from this device/)).toBeVisible();
  await accessible();
  await page.getByRole("button", { name: "Start import" }).click();
  await expect(page.getByText(/^Added 11 items\. 1 are not photos or videos\.$/)).toBeVisible({ timeout: 30_000 });

  await page.getByRole("complementary").getByRole("button", { name: "Add photos" }).click();
  await page.getByRole("button", { name: "Folder on the server…" }).click();
  await page.getByRole("button", { name: "photos", exact: true }).click();
  await page.getByRole("button", { name: "day one" }).click();
  await expect(page.getByText("Nothing to choose in this folder.")).toBeVisible();
  await accessible();
  await page.getByRole("button", { name: "Use this folder" }).click();
  await page.getByRole("button", { name: "Start import" }).click();
  await open("Media library");
  // The picture on the server is the same as one of the device.
  await expect(page.getByRole("list", { name: "Media" }).getByRole("listitem")).toHaveCount(11);
});

test("a guest in the network opens the shared collection", async ({ browser }) => {
  await open("Collections");
  await page.getByRole("button", { name: "New collection" }).click();
  await page.getByRole("textbox", { name: "Name" }).fill("The best");
  await page.getByText("By hand").click();
  await page.getByRole("button", { name: "Create collection" }).click();
  await open("Media library");
  const tile = page.getByRole("list", { name: "Media" }).getByRole("listitem").nth(4);
  await expect(tile.getByRole("img").or(tile.locator("img"))).toBeVisible({ timeout: 20_000 });
  await tile.click({ button: "right" });
  await expect(page.getByRole("menuitem", { name: "Show original file" })).toHaveCount(0);
  await page.getByRole("menuitem", { name: /collection/i }).hover();
  await page.getByRole("menuitem", { name: "The best" }).click();
  await open("Collections");
  await page.getByRole("link", { name: /The best/ }).click();
  await page.getByRole("button", { name: "Who can see it" }).click();
  await page.getByText("All participants").click();
  await page.getByRole("button", { name: "Share 1 item" }).click();

  await open("Sharing and hosting");
  await expect(page.getByText("Memento cannot keep the computer awake")).toBeVisible();
  await page.getByRole("button", { name: "Start sharing" }).click();
  await expect(page.getByText("Enter the address of this computer in your network first.")).toBeVisible();
  await page.getByLabel("Address of the computer Memento runs on").fill("127.0.0.1");
  await page.getByLabel("Address of the computer Memento runs on").press("Enter");
  await page.getByRole("button", { name: "Start sharing" }).click();
  await expect(page.getByText("The server answers on this computer.")).toBeVisible({ timeout: 20_000 });
  await accessible();
  await page.getByRole("button", { name: "New invitation" }).click();
  await page.getByRole("switch", { name: "I approve each person" }).click();
  await page.getByRole("button", { name: "Create link" }).click();
  await page.getByRole("button", { name: "Copy link" }).last().click();
  const link = await page.evaluate(() => navigator.clipboard.readText());
  expect(link).toMatch(/^http:\/\/127\.0\.0\.1:8420\/join#/);
  await page.keyboard.press("Escape");

  const context = await browser.newContext();
  const guest = await context.newPage();
  await enter(guest, link, "Priya");
  await expect(guest.getByRole("link", { name: /The best/ })).toBeVisible();
  // The pages of the host do not exist at the address of the guests.
  for (const path of ["/auth/state", "/api/events", "/log"])
    expect((await guest.request.get(`http://127.0.0.1:8420${path}`)).headers()["content-type"]).not.toContain("plain");
  expect((await guest.request.get("http://127.0.0.1:8420/api/events")).status()).toBe(404);
  expect((await guest.request.get(`${base}/api/events`)).status()).toBe(401);
  await context.close();
});

test("a backup is written to the shared folder and restored", async () => {
  await open("Settings");
  await page.getByRole("button", { name: "Backup" }).click();
  await page.getByRole("button", { name: "Create backup…" }).click();
  await page.getByRole("button", { name: "Choose…" }).click();
  await page.getByRole("button", { name: "backups", exact: true }).click();
  await page.getByRole("button", { name: "Use this folder" }).click();
  await page.getByLabel("Passphrase", { exact: true }).fill("for the backup");
  await page.getByLabel("Repeat the passphrase").fill("for the backup");
  await page.getByRole("dialog").getByRole("button", { name: "Create backup" }).click();
  const written = () => readdirSync(join(folder, "backups")).filter((f) => f.endsWith(".memento")).length;
  await expect.poll(written, { timeout: 20_000 }).toBe(1);

  await page.getByRole("button", { name: "Restore a backup…" }).click();
  await page.getByRole("button", { name: "Choose…" }).click();
  await page.getByRole("button", { name: "backups", exact: true }).click();
  await page.getByRole("button", { name: /Memento backup/ }).click();
  await expect(page.getByText(/^Created .* with original photos/)).toBeVisible();
  await page.getByLabel("Passphrase").fill("for the backup");
  await page.getByText("Replace the current library.").click();
  await page.getByRole("button", { name: "Restore and restart" }).click();
  await expect(page.getByRole("link", { name: "Sharing is off" })).toBeVisible({ timeout: 20_000 });
  await open("Collections");
  await expect(page.getByRole("link", { name: /The best/ })).toBeVisible();
});

test("after a restart everything is locked until the host signs in", async () => {
  await stop();
  await start();
  expect(output).not.toContain("setup=");
  await page.goto(base);
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await accessible();
  await page.getByLabel("Password").fill("something else");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByText("This password is not correct.")).toBeVisible();
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await open("Media library");
  await expect(page.getByRole("list", { name: "Media" }).getByRole("listitem")).toHaveCount(11);

  await open("Settings");
  await page.getByRole("button", { name: "Privacy" }).click();
  await expect(page.getByText("Photos and videos themselves are not encrypted")).toBeVisible();
  await accessible();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
});
