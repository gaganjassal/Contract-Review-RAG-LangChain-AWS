import { useQuery } from "@tanstack/react-query";

import { api } from "./api";

/** The signed-in user. The API enforces every permission; the UI only uses this to avoid
 *  offering actions that would be refused (e.g. upload for non-editors). */
export function useMe() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me, staleTime: 5 * 60_000 });
  return { me: me.data, canEdit: me.data?.is_editor ?? false };
}
