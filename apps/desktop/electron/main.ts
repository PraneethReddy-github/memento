import {
  app,
  BrowserWindow,
  clipboard,
  dialog,
  ipcMain,
  Menu,
  nativeImage,
  nativeTheme,
  powerSaveBlocker,
  session,
  shell,
  Tray,
  type IpcMainInvokeEvent,
} from "electron";
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { isAbsolute, join, resolve } from "node:path";
import { Backend } from "./backend";
import type { PickOptions } from "./bridge";
import { ORIGIN, registerScheme, serve } from "./protocol";

const MEDIA_EXTENSIONS = [
  ...["jpg", "jpeg", "jpe", "png", "webp", "gif", "heic", "heif", "hif", "avif", "tif", "tiff", "bmp"],
  ...["arw", "cr2", "cr3", "nef", "dng", "raf", "orf", "rw2", "pef", "srw"],
  ...["mp4", "m4v", "3gp", "mov", "mkv", "webm", "avi", "mts", "m2ts", "mpg", "mpeg", "wmv"],
];

const devServer = app.isPackaged ? null : (process.env.MEMENTO_DEV_SERVER ?? null);
const here = import.meta.dirname; // dist/main
const project = resolve(here, "../../../..");
const resources = app.isPackaged ? process.resourcesPath : project;

registerScheme();
// The shell itself has no reason to use the network; only the map tiles do, when switched on.
app.commandLine.appendSwitch("disable-background-networking");
app.commandLine.appendSwitch("disable-component-update");
if (process.env.MEMENTO_USER_DATA) app.setPath("userData", process.env.MEMENTO_USER_DATA);

function backendPaths(): ConstructorParameters<typeof Backend>[0] {
  const windows = process.platform === "win32";
  const data = process.env.MEMENTO_DATA ?? join(app.getPath("userData"), "data");
  if (app.isPackaged) {
    const runtime = join(resources, "python");
    return {
      python: windows ? join(runtime, "python.exe") : join(runtime, "bin", "python3"),
      source: join(resources, "backend"),
      portal: join(resources, "portal"),
      data,
      models: null,
      ffmpeg: join(resources, "ffmpeg"),
    };
  }
  const venv = join(project, "backend", ".venv");
  return {
    python: process.env.MEMENTO_PYTHON ?? (windows ? join(venv, "Scripts", "python.exe") : join(venv, "bin", "python")),
    source: join(project, "backend"),
    portal: join(project, "apps", "portal", "dist"),
    data,
    models: process.env.MEMENTO_MODELS ?? null,
    ffmpeg: process.env.MEMENTO_FFMPEG_DIR ?? null,
  };
}

let window: BrowserWindow | null = null;
let tray: Tray | null = null;
let backend: Backend;
let blocker: number | null = null;
let sharing = false;
let quitting = false;

const icon = (): string => join(app.isPackaged ? resources : join(project, "apps", "desktop", "build"), "icon.png");

// -- window --------------------------------------------------------------------------------------

interface Bounds {
  width: number;
  height: number;
  x?: number;
  y?: number;
  maximized?: boolean;
}

const boundsFile = (): string => join(app.getPath("userData"), "window.json");

function savedBounds(): Bounds {
  try {
    const saved = JSON.parse(readFileSync(boundsFile(), "utf8")) as Bounds;
    if (saved.width >= 400 && saved.height >= 300) return saved;
  } catch {
    // First start or a damaged file.
  }
  return { width: 1360, height: 860 };
}

function createWindow(): void {
  const { maximized, ...bounds } = savedBounds();
  const dark = nativeTheme.shouldUseDarkColors;
  window = new BrowserWindow({
    ...bounds,
    minWidth: 860,
    minHeight: 560,
    show: false,
    title: "Memento",
    icon: icon(),
    backgroundColor: dark ? "#101112" : "#f3f4f5",
    titleBarStyle: process.platform === "darwin" ? "hiddenInset" : "hidden",
    titleBarOverlay: process.platform === "darwin" || {
      color: "#00000000",
      symbolColor: dark ? "#c4c6c9" : "#45484d",
      height: 40,
    },
    webPreferences: {
      preload: join(here, "preload.cjs"),
      contextIsolation: true,
      sandbox: true,
      nodeIntegration: false,
      webviewTag: false,
      spellcheck: false,
      additionalArguments: [`--memento-version=${app.getVersion()}`],
    },
  });
  if (maximized) window.maximize();
  window.once("ready-to-show", () => window?.show());
  window.on("close", (event) => {
    if (window) {
      const state: Bounds = { ...window.getNormalBounds(), maximized: window.isMaximized() };
      writeFileSync(boundsFile(), JSON.stringify(state));
    }
    if (sharing && !quitting) {
      event.preventDefault();
      void askWhileSharing();
    }
  });
  window.on("closed", () => {
    window = null;
  });
  void window.loadURL(`${ORIGIN}/`);
}

function showWindow(): void {
  if (!window) createWindow();
  if (window?.isMinimized()) window.restore();
  window?.show();
  window?.focus();
}

async function askWhileSharing(): Promise<void> {
  const { response } = await dialog.showMessageBox(window!, {
    type: "question",
    message: "Memento is sharing galleries",
    detail:
      "Participants can only open their galleries while Memento runs on this computer. Keep it running in the background?",
    buttons: ["Keep sharing", "Stop sharing and quit", "Cancel"],
    defaultId: 0,
    cancelId: 2,
    noLink: true,
  });
  if (response === 0) window?.hide();
  else if (response === 1) quit();
}

function quit(): void {
  quitting = true;
  app.quit();
}

// -- sharing in the background ---------------------------------------------------------------------

/** Follows the state of sharing for the tray, the sleep blocker and the question when closing. */
async function followHosting(): Promise<void> {
  while (!quitting) {
    if (backend.state.state === "ready") {
      try {
        const answer = await backend.request("/api/hosting");
        const settings = await backend.request("/api/settings");
        const { running } = (await answer.json()) as { running: boolean };
        const { hosting } = (await settings.json()) as { hosting: { keep_awake: boolean } };
        applySharing(running, running && hosting.keep_awake);
      } catch {
        applySharing(false, false);
      }
    } else applySharing(false, false);
    await new Promise((done) => setTimeout(done, 3000));
  }
}

function applySharing(running: boolean, awake: boolean): void {
  sharing = running;
  if (awake && blocker === null) blocker = powerSaveBlocker.start("prevent-app-suspension");
  if (!awake && blocker !== null) {
    powerSaveBlocker.stop(blocker);
    blocker = null;
  }
  if (running && !tray) {
    tray = new Tray(nativeImage.createFromPath(icon()).resize({ width: 18, height: 18 }));
    tray.setToolTip("Memento is sharing galleries");
    tray.setContextMenu(
      Menu.buildFromTemplate([
        { label: "Open Memento", click: showWindow },
        {
          label: "Stop sharing",
          click: () => void backend.request("/api/hosting/stop", { method: "POST" }).catch(() => undefined),
        },
        { type: "separator" },
        { label: "Quit", click: quit },
      ]),
    );
    tray.on("click", showWindow);
  }
  if (!running && tray) {
    tray.destroy();
    tray = null;
    if (window && !window.isVisible()) showWindow();
  }
}

// -- requests of the interface ---------------------------------------------------------------------

function handle<A extends unknown[], R>(channel: string, action: (...args: A) => R): void {
  ipcMain.handle(channel, (event: IpcMainInvokeEvent, ...args: unknown[]) => {
    if (!event.senderFrame?.url.startsWith(`${ORIGIN}/`)) throw new Error("Refused.");
    return action(...(args as A));
  });
}

function registerIpc(): void {
  handle("backend:current", () => backend.state);
  handle("backend:restart", () => backend.restart());
  handle("dialog:pick", async (options: PickOptions) => {
    const mac = process.platform === "darwin";
    const { filePaths } = await dialog.showOpenDialog(window!, {
      title: String(options.title).slice(0, 200),
      properties:
        options.kind === "folder"
          ? ["openDirectory", "createDirectory", "multiSelections"]
          : ["openFile", "multiSelections", ...(mac && options.kind === "media" ? (["openDirectory"] as const) : [])],
      ...(options.kind === "media"
        ? {
            filters: [
              {
                name: "Photos and videos",
                extensions: [...MEDIA_EXTENSIONS, ...MEDIA_EXTENSIONS.map((e) => e.toUpperCase())],
              },
            ],
          }
        : {}),
    });
    return filePaths;
  });
  handle("shell:reveal", (path: unknown) => {
    if (typeof path !== "string" || !isAbsolute(path) || !existsSync(path)) return false;
    shell.showItemInFolder(path);
    return true;
  });
  handle("shell:open", async (address: unknown) => {
    if (typeof address !== "string" || !URL.canParse(address)) return false;
    if (!["https:", "http:"].includes(new URL(address).protocol)) return false;
    await shell.openExternal(address);
    return true;
  });
  handle("shell:logs", () => shell.openPath(join(backend.paths.data, "logs")).then(() => undefined));
  handle("clipboard:write", (text: unknown) => clipboard.writeText(String(text).slice(0, 100_000)));
  handle("window:theme", (theme: unknown, colors: { background: unknown; symbols: unknown }) => {
    if (theme === "system" || theme === "light" || theme === "dark") nativeTheme.themeSource = theme;
    const hex = (value: unknown): value is string => typeof value === "string" && /^#[0-9a-f]{6}$/i.test(value);
    if (!window || !hex(colors.background) || !hex(colors.symbols)) return;
    window.setBackgroundColor(colors.background);
    if (process.platform !== "darwin") window.setTitleBarOverlay({ color: "#00000000", symbolColor: colors.symbols });
  });
  handle("app:licenses", () =>
    readFile(join(resources, "THIRD-PARTY-NOTICES.md"), "utf8").catch(() => "The license notices are missing."),
  );
}

function lockDown(): void {
  // Chromium would download spelling dictionaries from Google.
  session.defaultSession.setSpellCheckerLanguages([]);
  session.defaultSession.setSpellCheckerEnabled(false);
  app.on("web-contents-created", (_event, contents) => {
    contents.setWindowOpenHandler(() => ({ action: "deny" }));
    contents.on("will-navigate", (event, url) => {
      if (!url.startsWith(`${ORIGIN}/`)) event.preventDefault();
    });
    contents.on("will-attach-webview", (event) => event.preventDefault());
  });
  session.defaultSession.setPermissionRequestHandler((_contents, permission, answer) =>
    answer(permission === "fullscreen"),
  );
  session.defaultSession.setPermissionCheckHandler((_contents, permission) => permission === "fullscreen");
}

function buildMenu(): void {
  const mac = process.platform === "darwin";
  Menu.setApplicationMenu(
    Menu.buildFromTemplate([
      ...(mac ? [{ role: "appMenu" as const }] : []),
      { role: "editMenu" },
      {
        label: "View",
        submenu: [
          { role: "togglefullscreen" },
          { role: "zoomIn" },
          { role: "zoomOut" },
          { role: "resetZoom" },
          ...(app.isPackaged ? [] : [{ role: "reload" as const }, { role: "toggleDevTools" as const }]),
        ],
      },
      { role: "windowMenu" },
    ]),
  );
}

// -- life cycle ------------------------------------------------------------------------------------

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on("second-instance", showWindow);
  app.on("activate", showWindow);
  app.on("window-all-closed", () => {
    if (!sharing) quit();
  });
  let finished = false;
  app.on("before-quit", (event) => {
    if (finished) return;
    event.preventDefault();
    quitting = true;
    void backend.stop().finally(() => {
      finished = true;
      app.quit();
    });
  });
  void app.whenReady().then(() => {
    app.setAppUserModelId("app.memento.desktop");
    backend = new Backend(backendPaths());
    backend.on("state", (state) => window?.webContents.send("backend:state", state));
    lockDown();
    buildMenu();
    registerIpc();
    serve(join(here, "..", "renderer"), backend, devServer);
    createWindow();
    backend.start();
    void followHosting();
  });
}
