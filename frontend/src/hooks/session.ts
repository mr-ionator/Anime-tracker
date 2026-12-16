import type { QueryClient } from "@tanstack/react-query";
import type { User } from "../api/types";

/** Switch who is signed in and drop everything cached for whoever was before. */
export function switchUser(qc: QueryClient, user: User | null) {
  // Update "me" in place: clearing the whole cache would leave the app watching a discarded query.
  qc.setQueryData(["me"], user);
  qc.removeQueries({ predicate: (q) => q.queryKey[0] !== "me" });
}
