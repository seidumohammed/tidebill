import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useOutletContext } from "react-router-dom";
import { client, unwrap, type Session } from "./api";

export type Workspace = Session["workspaces"][number];

export function useSession() {
  return useQuery({
    queryKey: ["session"],
    queryFn: () => unwrap(client.GET("/api/auth/session/")),
    staleTime: Infinity,
  });
}

/** Replace the session and drop everything loaded for the previous person. */
export function useSetSession() {
  const queries = useQueryClient();
  return (session: Session) => {
    queries.removeQueries({ predicate: (query) => query.queryKey[0] !== "session" });
    queries.setQueryData(["session"], session);
  };
}

export function useWorkspace() {
  const workspace = useOutletContext<Workspace>();
  return { ...workspace, canEdit: workspace.role !== "viewer", isOwner: workspace.role === "owner" };
}
