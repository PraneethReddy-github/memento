import { useQueries, type QueryKey } from "@tanstack/react-query";
import { useCallback, useState } from "react";

const PAGE = 100;

/** Loads list items in pages around the visible range. */
export function usePages<T>(key: QueryKey, total: number, fetchPage: (offset: number, limit: number) => Promise<T[]>) {
  const [pages, setPages] = useState<[number, number]>([0, 0]);
  const onRange = useCallback((first: number, last: number) => {
    const from = Math.floor(first / PAGE);
    const to = Math.floor(last / PAGE);
    setPages((p) => (p[0] === from && p[1] === to ? p : [from, to]));
  }, []);
  const lastPage = Math.max(0, Math.ceil(total / PAGE) - 1);
  const from = Math.min(pages[0], lastPage);
  const to = Math.min(pages[1], lastPage);
  const wanted = total ? Array.from({ length: to - from + 1 }, (_, i) => from + i) : [];
  const results = useQueries({
    queries: wanted.map((page) => ({
      queryKey: [...key, "page", page],
      queryFn: () => fetchPage(page * PAGE, PAGE),
      staleTime: 60_000,
    })),
  });
  const get = (index: number): T | undefined => {
    const page = Math.floor(index / PAGE) - from;
    return results[page]?.data?.[index % PAGE];
  };
  return { get, onRange, loading: results.some((r) => r.isPending) };
}
