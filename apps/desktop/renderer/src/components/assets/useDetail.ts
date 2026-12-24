import { useQuery } from "@tanstack/react-query";
import { get } from "../../lib/api";
import type { AssetDetail } from "../../lib/types";

export const useDetail = (id: string | undefined) =>
  useQuery({
    queryKey: ["assets", "detail", id],
    queryFn: ({ signal }) => get<AssetDetail>(`/api/assets/${id}`, undefined, signal),
    enabled: Boolean(id),
  });
