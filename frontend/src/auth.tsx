// Who is logged in, shared by every page. The answer comes from GET /api/auth/me: the browser can't read
// the login cookie itself (it's HttpOnly), so it asks the server.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";

import { api, ApiError, type User } from "./api";

export function useMe() {
  return useQuery<User | null>({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api.me();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null; // not logged in: a normal answer, not an error
        throw e;
      }
    },
    staleTime: 5 * 60 * 1000,
  });
}

/** After logging in or out: forget everything cached for the previous user, then refresh who's logged in. */
export function useResetSession() {
  const client = useQueryClient();
  return async () => {
    client.clear();
    await client.fetchQuery({ queryKey: ["me"], queryFn: () => api.me().catch(() => null) });
  };
}

/** Wraps pages that need a login. Without one, it sends the visitor to /login and remembers where they were going. */
export function RequireLogin({ children }: { children: ReactNode }) {
  const { data: user, isPending } = useMe();
  const location = useLocation();
  if (isPending) return <p className="p-8 text-slate-500">Loading…</p>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  return children;
}
