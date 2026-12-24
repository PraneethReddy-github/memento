import { spawn, type ChildProcess } from "node:child_process";
import { randomBytes } from "node:crypto";
import { EventEmitter } from "node:events";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { createInterface } from "node:readline";
import type { BackendState } from "./bridge";
import { loadSecrets } from "./keys";

export interface BackendPaths {
  python: string;
  /** Folder that contains the ``memento`` Python package. */
  source: string;
  portal: string;
  data: string;
  models: string | null;
  ffmpeg: string | null;
}

const RESTARTS = 3;
const RESTART_WINDOW_MS = 5 * 60_000;

/** Runs the Python service, restarts it after a crash and holds the only copy of its access token. */
export class Backend extends EventEmitter<{ state: [BackendState] }> {
  state: BackendState = { state: "starting" };
  readonly token = randomBytes(32).toString("base64url");
  port = 0;
  private child: ChildProcess | null = null;
  private crashes: number[] = [];
  private stopping = false;

  constructor(readonly paths: BackendPaths) {
    super();
  }

  get log(): string {
    return join(this.paths.data, "logs", "backend.log");
  }

  private set(state: BackendState): void {
    this.state = state;
    this.emit("state", state);
  }

  private fail(code: string, message: string): void {
    this.set({ state: "failed", code, message, log: this.log });
  }

  start(): void {
    if (this.child) return;
    this.stopping = false;
    this.set({ state: "starting" });
    const { python, source, portal, data, models, ffmpeg } = this.paths;
    if (!existsSync(python)) {
      this.fail("runtime_missing", "The processing service is not installed completely. Reinstall Memento.");
      return;
    }
    let hello: string;
    try {
      hello = JSON.stringify({ token: this.token, ...loadSecrets(data) });
    } catch (error) {
      this.fail("keychain", (error as Error).message);
      return;
    }
    const args = ["-m", "memento", "--data", data, "--portal", portal, ...(models ? ["--models", models] : [])];
    const child = spawn(python, args, {
      cwd: source,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
      env: {
        ...process.env,
        PYTHONPATH: source,
        PYTHONNOUSERSITE: "1",
        PYTHONDONTWRITEBYTECODE: "1",
        PYTHONUTF8: "1",
        ...(ffmpeg ? { MEMENTO_FFMPEG_DIR: ffmpeg } : {}),
      },
    });
    this.child = child;
    let failure: { code: string; message: string } | null = null;
    let errors = "";
    child.stdin.on("error", () => undefined);
    child.stdin.write(`${hello}\n`);
    child.stderr.on("data", (chunk: Buffer) => {
      errors = (errors + chunk.toString()).slice(-4000);
    });
    createInterface({ input: child.stdout }).on("line", (line) => {
      try {
        const message = JSON.parse(line) as { event: string; port?: number; code?: string; message?: string };
        if (message.event === "ready" && message.port) {
          this.port = message.port;
          this.set({ state: "ready" });
        } else if (message.event === "error") {
          failure = { code: message.code ?? "start_failed", message: message.message ?? "" };
        }
      } catch {
        // Anything that is not part of the protocol is noise from a library.
      }
    });
    child.on("error", (error) => {
      failure = { code: "start_failed", message: error.message };
    });
    child.on("close", (code) => {
      this.child = null;
      this.port = 0;
      if (this.stopping) {
        this.set({ state: "stopped" });
        return;
      }
      if (failure) {
        this.fail(failure.code, failure.message);
        return;
      }
      const now = Date.now();
      this.crashes = [...this.crashes.filter((t) => now - t < RESTART_WINDOW_MS), now];
      if (this.crashes.length > RESTARTS) {
        const last = errors.trim().split("\n").at(-1) ?? "";
        this.fail("crashed", `The processing service keeps stopping (code ${code}). ${last}`.trim());
      } else {
        this.set({ state: "starting" });
        setTimeout(() => this.start(), 800 * this.crashes.length);
      }
    });
  }

  /** Closing its input asks the service to finish; it is killed when it does not react. */
  async stop(): Promise<void> {
    const child = this.child;
    this.stopping = true;
    if (!child) return;
    await new Promise<void>((resolve) => {
      const timer = setTimeout(() => child.kill("SIGKILL"), 20_000);
      child.once("close", () => {
        clearTimeout(timer);
        resolve();
      });
      child.stdin?.end();
    });
  }

  async restart(): Promise<void> {
    await this.stop();
    this.crashes = [];
    this.start();
  }

  request(path: string, init: RequestInit = {}): Promise<Response> {
    const headers = new Headers(init.headers);
    headers.set("authorization", `Bearer ${this.token}`);
    return fetch(`http://127.0.0.1:${this.port}${path}`, { ...init, headers });
  }
}
