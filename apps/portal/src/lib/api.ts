import { toast } from "@memento/ui";
import { QueryCache, QueryClient, useMutation, type UseMutationOptions } from "@tanstack/react-query";
import type { Me } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
  ) {
    super(message);
  }
}

/** The organiser's computer did not answer: it may be asleep, switched off or on another network. */
export class Unreachable extends Error {
  constructor() {
    super("The organiser’s computer cannot be reached right now.");
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export function url(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value != null && value !== "") params.set(key, String(value));
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

export function failure(status: number, text: string): Error {
  try {
    const { error } = JSON.parse(text) as { error: { code: string; message: string } };
    return new ApiError(error.message, error.code, status);
  } catch {
    // Not from Memento: a proxy or tunnel answers in its place when the computer is away.
    return new Unreachable();
  }
}

let token = "";
export const csrf = (): string => token;

export async function call<T>(
  method: string,
  path: string,
  options: { json?: unknown; body?: Blob; headers?: Record<string, string>; signal?: AbortSignal } = {},
): Promise<T> {
  const { json, body, headers, signal } = options;
  let answer: Response;
  try {
    answer = await fetch(path, {
      method,
      signal: signal ?? null,
      body: json === undefined ? (body ?? null) : JSON.stringify(json),
      headers: {
        ...(method === "GET" ? {} : { "x-csrf-token": token }),
        ...(json === undefined ? {} : { "content-type": "application/json" }),
        ...headers,
      },
    });
  } catch (error) {
    throw signal?.aborted ? error : new Unreachable();
  }
  if (!answer.ok) throw failure(answer.status, await answer.text());
  return (await answer.json()) as T;
}

export const get = <T>(path: string, query?: Query): Promise<T> => call<T>("GET", url(path, query));
export const post = <T = unknown>(path: string, json: unknown = {}): Promise<T> => call<T>("POST", path, { json });
export const del = <T = unknown>(path: string): Promise<T> => call<T>("DELETE", path);

/** The signed-in participant, or null for a visitor. */
export async function fetchMe(): Promise<Me | null> {
  try {
    const me = await get<Me>("/api/me");
    token = me.csrf;
    return me;
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return null;
    throw error;
  }
}

const retryable = (error: unknown): boolean => !(error instanceof ApiError) || error.status >= 500;

export const queryClient: QueryClient = new QueryClient({
  queryCache: new QueryCache({
    onError: (error) => {
      // Access can end or change at any moment; the profile decides what is shown.
      if (error instanceof ApiError && (error.status === 401 || error.code === "awaiting_approval")) void refreshMe();
    },
  }),
  defaultOptions: {
    queries: { staleTime: 30_000, retry: (failures, error) => failures < 2 && retryable(error), retryDelay: 1000 },
  },
});

export const refreshMe = (): Promise<void> => queryClient.invalidateQueries({ queryKey: ["me"] });

/** Forget everything about the previous person before somebody else uses this browser. */
export async function startOver(): Promise<void> {
  queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== "me" });
  await queryClient.resetQueries({ queryKey: ["me"] });
}

export function useAction<V = void, R = unknown>(
  run: (variables: V) => Promise<R>,
  options: Omit<UseMutationOptions<R, Error, V>, "mutationFn"> = {},
) {
  return useMutation<R, Error, V>({
    mutationFn: run,
    onError: (error) => {
      if (error instanceof ApiError && (error.status === 401 || error.code === "csrf")) void refreshMe();
      toast.bad(error);
    },
    ...options,
  });
}
