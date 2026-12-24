import AxeBuilder from "@axe-core/playwright";
import { devices, type BrowserContext, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { enter, expect, settled, test, until } from "./service.ts";

const { defaultBrowserType: _, ...phone } = devices["iPhone 15"];
test.use(phone);

/** Problems the browser reports, such as blocked scripts or styles. Refused requests are expected in some tests. */
const problems: string[] = [];
test.beforeEach(({ page }) => {
  problems.length = 0;
  page.on("pageerror", (error) => problems.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && !message.text().startsWith("Failed to load resource"))
      problems.push(message.text());
  });
});
test.afterEach(() => expect(problems).toEqual([]));

async function accessible(page: Page): Promise<void> {
  // Transitions would otherwise be measured half way.
  await page.waitForTimeout(350);
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"])
    .analyze();
  expect(violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
}

const pictures = (page: Page) => page.getByRole("list", { name: "Photos and videos" }).getByRole("button");

test("a guest enters with the PIN, is approved and sees only what is shared", async ({ page, service }) => {
  const invitation = await service.invite({ pin: "2468", require_approval: true });
  await page.goto(invitation.url);
  await expect(page.getByRole("heading", { name: "Summer hike" })).toBeVisible();
  await expect(page.getByText("There is no advertising or tracking.")).toBeVisible();
  await accessible(page);
  await page.getByLabel("Your name").fill("Mira");
  await page.getByLabel("Event PIN").fill("1111");
  await page.getByRole("button", { name: "Accept and join" }).click();
  await expect(page.getByText("This PIN is not correct.")).toBeVisible();
  await page.getByLabel("Event PIN").fill("2468");
  await page.getByRole("button", { name: "Accept and join" }).click();

  await expect(page.getByRole("heading", { name: "Hello Mira, almost there" })).toBeVisible();
  expect((await page.request.get(`${service.url}/api/gallery`)).status()).toBe(403);
  const people = await service.api<{ id: string; display_name: string }[]>(
    "GET",
    `/api/participants?event_id=${service.event}`,
  );
  const mira = people.find((p) => p.display_name === "Mira")!;
  await service.api("POST", `/api/participants/${mira.id}/status`, { status: "active" });
  await expect(page.getByText("No photos for you yet")).toBeVisible({ timeout: 15_000 });

  await service.share("Hills");
  await page.reload();
  await expect(page.getByRole("link", { name: /Hills/ })).toBeVisible();
  await expect(pictures(page).first()).toBeVisible();
  await accessible(page);
});

test("browsing, favorites and the back button", async ({ page, service }) => {
  await service.share("Everything");
  await enter(page, (await service.invite()).url, "Noor");
  await pictures(page).first().click();
  const viewer = page.getByRole("dialog");
  await expect(viewer).toHaveAttribute("aria-label", /1 of 10/);
  await accessible(page);
  await page.keyboard.press("ArrowRight");
  await expect(viewer).toHaveAttribute("aria-label", /2 of 10/);
  await viewer.getByRole("button", { name: "Add to favorites" }).click();
  await expect(viewer.getByRole("button", { name: "Remove from favorites" })).toBeVisible();
  await viewer.getByRole("button", { name: "Details" }).click();
  await expect(page.getByText("Because it was shared")).toBeVisible();
  await page.getByRole("dialog", { name: "Details" }).getByRole("button", { name: "Close" }).click();
  await page.goBack();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await page.getByRole("link", { name: /Favorites/ }).click();
  await expect(pictures(page)).toHaveCount(1);

  await page.getByRole("button", { name: "Filter and view" }).click();
  await page.getByText("Videos", { exact: true }).click();
  await page.getByRole("button", { name: "Show" }).click();
  await expect(page.getByText("No picture fits this filter.")).toBeVisible();
});

test("a video plays and can be moved to another position", async ({ page, service }) => {
  await service.share("Clips");
  await enter(page, (await service.invite()).url, "Vera");
  await page.getByRole("button", { name: /^Video/ }).click();
  const video = page.locator("video");
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThan(1);
  await video.evaluate((v: HTMLVideoElement) => (v.currentTime = 3));
  await expect.poll(() => video.evaluate((v: HTMLVideoElement) => !v.seeking && v.currentTime >= 3)).toBe(true);
});

test("a selection is downloaded as one ZIP file with a size shown first", async ({ page, service }) => {
  await service.share("Downloads");
  await enter(page, (await service.invite()).url, "Ole");
  await page.getByRole("button", { name: "Select", exact: true }).click();
  await pictures(page).nth(0).click();
  await pictures(page).nth(1).click();
  await expect(page.getByText("2 selected")).toBeVisible();
  await page.getByRole("button", { name: "Select all 10" }).click();
  await page.getByRole("button", { name: "Download", exact: true }).click();
  await expect(page.getByText(/≈ [\d.]+ (KB|MB)/)).toHaveCount(2);
  await accessible(page);
  await page.getByRole("button", { name: "Prepare ZIP file" }).click();
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("link", { name: "Save" }).click(),
  ]);
  const zip = readFileSync(await download.path());
  // Every file in the archive has one entry in its directory at the end.
  expect(zip.toString("latin1").split("PK\u0001\u0002").length - 1).toBe(10);
});

test("an interrupted upload continues and waits for the host", async ({ page, service }) => {
  await enter(page, (await service.invite()).url, "Uma");
  await page.getByRole("link", { name: "Upload", exact: true }).click();
  let cut = 0;
  await page.route("**/api/uploads/*?offset=*", (route) => (cut++ ? route.continue() : route.abort("connectionreset")));
  const chooser = page.waitForEvent("filechooser");
  await page.getByRole("button", { name: "Choose photos and videos" }).click();
  await (
    await chooser
  ).setFiles([
    join(service.upload, "from-a-guest.jpg"),
    join(service.media, "hill-0.jpg"),
    join(service.media, "notes.txt"),
  ]);
  await expect(page.getByText("Received. The organiser still has to accept it.")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("This file is already part of the event.")).toBeVisible();
  await expect(page.getByText("is not a supported photo or video")).toBeVisible();
  expect(cut).toBeGreaterThan(1);
  await accessible(page);

  await settled(service.api);
  const waiting = await service.api<string[]>("POST", "/api/assets/ids", {
    event_id: service.event,
    view: "pending",
  });
  expect(waiting).toHaveLength(1);
  await service.api("POST", "/api/assets/trash", { ids: waiting });
});

test("nothing outside the own gallery can be reached", async ({ page, service }) => {
  const { api, url } = service;
  await enter(page, (await service.invite()).url, "Eve");
  await expect(page.getByRole("link", { name: "You", exact: true })).toBeVisible();
  const foreign = await api<string[]>("POST", "/api/assets/ids", { event_id: service.other });
  expect(foreign).toHaveLength(2);
  const paths = ["thumb", "preview", "video", "download", "download?variant=optimized"].map(
    (v) => `/media/${foreign[0]}/${v}`,
  );
  for (const path of [...paths, `/api/items/${foreign[0]}`])
    expect((await page.request.get(url + path)).status(), path).toBe(404);
  for (const path of ["/api/events", "/api/assets/query", "/api/people", "/api/settings", "/api/backup"])
    expect((await page.request.get(url + path)).status(), path).toBe(404);
  for (const path of [
    "/..%2f..%2fdata/memento.db",
    "/assets/..%2f..%2f..%2fpackage.json",
    "/%2e%2e/%2e%2e/etc/passwd",
  ]) {
    const answer = await page.request.get(url + path);
    expect(answer.headers()["content-type"], path).toContain("text/html");
    expect(await answer.text()).toContain('<div id="root">');
  }
  // Changes without the token of the session are refused, even with the cookie.
  expect((await page.request.post(`${url}/api/sign-out`, { data: {} })).status()).toBe(403);
  const stranger = await page.context().browser()!.newContext();
  const own = await api<string[]>("POST", "/api/assets/ids", { event_id: service.event });
  for (const path of [`/media/${own[0]}/thumb`, `/media/${own[0]}/download`, "/api/gallery", "/api/me"])
    expect((await stranger.request.get(url + path)).status(), path).toBe(401);
  await stranger.close();
});

test("invitations that ended explain themselves", async ({ page, service }) => {
  const invitation = await service.invite();
  await service.api("DELETE", `/api/invitations/${invitation.id}`);
  await page.goto(invitation.url);
  await expect(page.getByRole("heading", { name: "This invitation does not work" })).toBeVisible();
  await accessible(page);
  await page.goto(service.url);
  await expect(page.getByRole("heading", { name: "Open your invitation" })).toBeVisible();
  await page.getByLabel("Or paste the link here").fill("not a link");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByText("This is not a complete invitation link.")).toBeVisible();
  await accessible(page);
});

test("a second device gets the same gallery, once", async ({ page, service, browser }) => {
  await enter(page, (await service.invite()).url, "Tara");
  await page.getByRole("link", { name: "You", exact: true }).click();
  await accessible(page);
  await page.getByRole("button", { name: "Create a link for my other device" }).click();
  const link = await page.getByText(/\/join#/).innerText();
  await expect(page.getByRole("img", { name: /QR code/ })).toBeVisible();
  const open = async (): Promise<[BrowserContext, Page]> => {
    const context = await browser.newContext();
    const other = await context.newPage();
    await other.goto(link);
    return [context, other];
  };
  const [first, laptop] = await open();
  await laptop.getByRole("button", { name: "Sign in on this device" }).click();
  await laptop.getByRole("link", { name: "You", exact: true }).click();
  await expect(laptop.getByRole("heading", { name: "Tara" })).toBeVisible();
  await first.close();
  const [second, late] = await open();
  await expect(late.getByRole("heading", { name: "This invitation does not work" })).toBeVisible();
  await second.close();
});

test("leaving deletes the participant", async ({ page, service }) => {
  await enter(page, (await service.invite()).url, "Leo");
  await page.getByRole("link", { name: "You", exact: true }).click();
  await page.getByRole("button", { name: "Leave and delete my details" }).click();
  await page.getByRole("button", { name: "Leave and delete", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Open your invitation" })).toBeVisible();
  const people = await service.api<{ display_name: string }[]>("GET", `/api/participants?event_id=${service.event}`);
  expect(people.map((p) => p.display_name)).not.toContain("Leo");
});

test("access that the host ends stops working at once", async ({ page, service }) => {
  await service.share("Until later");
  await enter(page, (await service.invite()).url, "Finn");
  await expect(pictures(page).first()).toBeVisible();
  const people = await service.api<{ id: string; display_name: string }[]>(
    "GET",
    `/api/participants?event_id=${service.event}`,
  );
  await service.api("POST", `/api/participants/${people.find((p) => p.display_name === "Finn")!.id}/status`, {
    status: "blocked",
  });
  expect((await page.request.get(`${service.url}/api/gallery`)).status()).toBe(401);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Open your invitation" })).toBeVisible();
});

test("the page explains when the host computer is away", async ({ page, service }) => {
  await enter(page, (await service.invite()).url, "Ada");
  await expect(page.getByRole("link", { name: "You", exact: true })).toBeVisible();
  await page.route("**/api/**", (route) => route.abort("connectionrefused"));
  await page.reload();
  await expect(page.getByRole("heading", { name: "The gallery is not reachable" })).toBeVisible();
  await page.unroute("**/api/**");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("link", { name: "You", exact: true })).toBeVisible();
});

test.describe("on a computer in the dark", () => {
  test.use({ viewport: { width: 1280, height: 800 }, isMobile: false, hasTouch: false, colorScheme: "dark" });

  test("the gallery and the profile are accessible", async ({ page, service }) => {
    await service.share("Dark");
    await enter(page, (await service.invite()).url, "Dana");
    await expect(pictures(page).first()).toBeVisible();
    await accessible(page);
    await page.getByRole("button", { name: "Filter and view" }).click();
    await accessible(page);
    await page.getByRole("button", { name: "Clear" }).click();
    await page.getByRole("link", { name: "You", exact: true }).click();
    await accessible(page);
    await until(async () => (await page.title()) === "Summer hike – Memento", "title");
  });
});
