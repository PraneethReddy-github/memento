import { toast } from "@memento/ui";
import { QueryCache, QueryClient, useMutation, type UseMutationOptions } from "@tanstack/react-query";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly code: string,
    readonly status: number,
  ) {
    super(message);
  }
}

type Query = Record<string, string | number | boolean | null | undefined>;

export async function call<T>(method: string, path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const answer = await fetch(path, {
    method,
    ...(signal ? { signal } : {}),
    ...(body === undefined
      ? {}
      : body instanceof ArrayBuffer
        ? { body }
        : { body: JSON.stringify(body), headers: { "content-type": "application/json" } }),
  });
  // Only in a browser: the session ended, and the page starts again with the sign-in form.
  if (answer.status === 401) location.reload();
  if (!answer.ok) {
    const failure = (await answer.json().catch(() => null)) as { error?: { code: string; message: string } } | null;
    throw new ApiError(
      failure?.error?.message ?? "Something went wrong.",
      failure?.error?.code ?? "unknown",
      answer.status,
    );
  }
  return (await answer.json()) as T;
}

export function url(path: string, query: Query = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) if (value != null && value !== "") params.set(key, String(value));
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

export const get = <T>(path: string, query?: Query, signal?: AbortSignal): Promise<T> =>
  call<T>("GET", url(path, query), undefined, signal);
export const post = <T = unknown>(path: string, body: unknown = {}, signal?: AbortSignal): Promise<T> =>
  call<T>("POST", path, body, signal);
export const patch = <T = unknown>(path: string, body: unknown): Promise<T> => call<T>("PATCH", path, body);
export const put = <T = unknown>(path: string, body: unknown): Promise<T> => call<T>("PUT", path, body);
export const del = <T = unknown>(path: string, body?: unknown): Promise<T> => call<T>("DELETE", path, body);

export const queryClient = new QueryClient({
  queryCache: new QueryCache(),
  defaultOptions: {
    queries: {
      // The live connection says when something changed; there is no reason to poll.
      staleTime: Infinity,
      refetchOnWindowFocus: false,
      retry: (failures, error) => failures < 3 && !(error instanceof ApiError && error.status < 500),
      retryDelay: 600,
    },
  },
});

/** A change requested by the user. Failures are always shown. */
export function useAction<V = void, R = unknown>(
  run: (variables: V) => Promise<R>,
  options: Omit<UseMutationOptions<R, Error, V>, "mutationFn"> = {},
) {
  return useMutation<R, Error, V>({
    mutationFn: run,
    onError: (error) => toast.bad(error),
    ...options,
  });
}
