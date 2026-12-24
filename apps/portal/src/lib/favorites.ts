import type { QueryKey } from "@tanstack/react-query";
import { call, queryClient, useAction } from "./api";
import type { Item, ItemDetail } from "./types";

/** Marks appear at once and are taken back when the server refuses. */
export function useFavorite() {
  return useAction<{ ids: string[]; favorite: boolean }, unknown>(
    async ({ ids, favorite }) => {
      for (const id of ids) await call(favorite ? "PUT" : "DELETE", `/api/items/${id}/favorite`);
    },
    {
      onMutate: ({ ids, favorite }) => {
        const chosen = new Set(ids);
        const mark = <T extends Item>(item: T): T =>
          chosen.has(item.id) ? { ...item, favorite: favorite ? 1 : 0 } : item;
        queryClient.setQueriesData<Item[]>(
          {
            predicate: ({ queryKey }: { queryKey: QueryKey }) => queryKey[0] === "gallery" && queryKey.includes("page"),
          },
          (items) => items?.map(mark),
        );
        for (const id of ids) queryClient.setQueryData<ItemDetail>(["item", id], (item) => item && mark(item));
      },
      onSettled: () => {
        void queryClient.invalidateQueries({ queryKey: ["gallery"] });
        void queryClient.invalidateQueries({ queryKey: ["item"] });
      },
    },
  );
}
