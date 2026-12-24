import { net, protocol } from "electron";
import { readFile } from "node:fs/promises";
import { extname, resolve, sep } from "node:path";
import type { Backend } from "./backend";

export const ORIGIN = "memento://app";

const TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".woff2": "font/woff2",
};

/** The interface has no network access of its own: everything it loads passes through this protocol. */
const CSP = [
  "default-src 'none'",
  "script-src 'self'",
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' blob: data:",
  "media-src 'self'",
  "font-src 'self'",
  "connect-src 'self'",
  "base-uri 'none'",
  "form-action 'none'",
  "frame-ancestors 'none'",
].join("; ");

const BACKEND = /^\/(api|media|faces|references)\/|^\/now$/;
const TILE = /^\/tiles\/(\d{1,2})\/(\d{1,7})\/(\d{1,7})$/;
const FORWARDED = ["range", "content-type", "accept", "if-none-match", "if-range"];

export function registerScheme(): void {
  protocol.registerSchemesAsPrivileged([
    { scheme: "memento", privileges: { standard: true, secure: true, supportFetchAPI: true, stream: true } },
  ]);
}

const refuse = (status: number, message: string): Response =>
  Response.json({ error: { code: "shell", message } }, { status });

export function serve(root: string, backend: Backend, devServer: string | null): void {
  const tiles = new TileSource(backend);

  protocol.handle("memento", async (request) => {
    const url = new URL(request.url);
    if (url.host !== "app") return refuse(404, "Not found.");
    try {
      if (BACKEND.test(url.pathname)) return await forward(backend, request, url);
      const tile = TILE.exec(url.pathname);
      if (tile) return await tiles.get(tile[1]!, tile[2]!, tile[3]!);
      if (devServer)
        return await net.fetch(devServer + url.pathname + url.search, { bypassCustomProtocolHandlers: true });
      return await file(root, url.pathname);
    } catch (error) {
      if (request.signal.aborted) return refuse(499, "Cancelled.");
      return refuse(502, error instanceof TypeError ? "The processing service does not answer." : String(error));
    }
  });
}

async function forward(backend: Backend, request: Request, url: URL): Promise<Response> {
  if (!backend.port) return refuse(503, "The processing service is starting.");
  const headers = new Headers();
  for (const name of FORWARDED) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const body = ["GET", "HEAD"].includes(request.method) ? null : await request.arrayBuffer();
  const answer = await backend.request(url.pathname + url.search, {
    method: request.method,
    headers,
    signal: request.signal,
    ...(body?.byteLength ? { body } : {}),
  });
  const out = new Headers(answer.headers);
  // The body arrives decoded; a stale length or encoding would corrupt it.
  if (out.has("content-encoding")) {
    out.delete("content-encoding");
    out.delete("content-length");
  }
  return new Response(answer.body, { status: answer.status, headers: out });
}

async function file(root: string, pathname: string): Promise<Response> {
  const wanted = resolve(root, `.${decodeURIComponent(pathname)}`);
  const inside = wanted.startsWith(resolve(root) + sep);
  const target = inside && extname(wanted) in TYPES ? wanted : resolve(root, "index.html");
  const content = await readFile(target).catch(() => null);
  if (!content) return refuse(404, "Not found.");
  return new Response(new Uint8Array(content), {
    headers: {
      "content-type": TYPES[extname(target)]!,
      "content-security-policy": CSP,
      "x-content-type-options": "nosniff",
    },
  });
}

/** Online map tiles, only while the host has switched them on in Settings. */
class TileSource {
  private template: string | null = null;
  private checked = 0;

  constructor(private readonly backend: Backend) {}

  async get(z: string, x: string, y: string): Promise<Response> {
    if (Date.now() - this.checked > 5000) {
      const settings = (await (await this.backend.request("/api/settings")).json()) as {
        privacy: { online_map: boolean; map_tiles_url: string };
      };
      this.template = settings.privacy.online_map ? settings.privacy.map_tiles_url : null;
      this.checked = Date.now();
    }
    if (!this.template) return refuse(403, "The online map is switched off.");
    const address = this.template.replace("{z}", z).replace("{x}", x).replace("{y}", y);
    const answer = await net.fetch(address, { headers: { "user-agent": "Memento/1.0 (desktop photo library)" } });
    const type = answer.headers.get("content-type") ?? "";
    if (!answer.ok || !type.startsWith("image/")) return refuse(502, "The map server did not send a map tile.");
    return new Response(answer.body, { headers: { "content-type": type, "cache-control": "max-age=604800" } });
  }
}
