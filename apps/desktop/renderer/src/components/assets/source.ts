import { EMPTY, type Shapes, usePages } from "@memento/ui";
import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { post } from "../../lib/api";
import type { Asset, AssetFilter } from "../../lib/types";

/** Where a grid gets its items from: a filter on the library or a fixed list such as search results. */
export interface Source {
  key: string;
  shapes: Shapes;
  loading: boolean;
  error: Error | null;
  get: (index: number) => Asset | undefined;
  onRange: (first: number, last: number) => void;
  ids: (first?: number, count?: number) => Promise<string[]>;
}

export function useLibrary(filter: AssetFilter, enabled = true): Source {
  const key = JSON.stringify(filter);
  const layout = useQuery({
    queryKey: ["assets", "layout", key],
    queryFn: ({ signal }) => post<Shapes>("/api/assets/layout", filter, signal),
    enabled,
  });
  const shapes = layout.data ?? EMPTY;
  const pages = usePages<Asset>(["assets", "items", key], shapes.ratios.length, (offset, limit) =>
    post<Asset[]>("/api/assets/query", { ...filter, offset, limit }),
  );
  return {
    key,
    shapes,
    loading: layout.isPending && enabled,
    error: layout.error,
    get: pages.get,
    onRange: pages.onRange,
    ids: (offset = 0, limit = 200_000) => post<string[]>("/api/assets/ids", { ...filter, offset, limit }),
  };
}

export function useList(key: string, assets: Asset[] | undefined, loading: boolean, error: Error | null): Source {
  const shapes = useMemo<Shapes>(
    () => ({
      groups: assets?.length ? [{ day: null, count: assets.length }] : [],
      ratios: (assets ?? []).map((a) =>
        a.width && a.height ? Math.min(400, Math.max(40, (a.width * 100) / a.height)) : 100,
      ),
    }),
    [assets],
  );
  return {
    key,
    shapes,
    loading,
    error,
    get: (index) => assets?.[index],
    onRange: () => undefined,
    ids: (first = 0, count = Infinity) => Promise.resolve((assets ?? []).slice(first, first + count).map((a) => a.id)),
  };
}
