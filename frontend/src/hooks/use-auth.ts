// ============================================================
// hooks/use-auth.ts
// Real backend-verified identity — replaces the old localStorage-based
// use-role.ts. Role and identity always come from GET /auth/me, which
// reads the httpOnly session cookie; there is no client-side login check
// left to trust or spoof.
// ============================================================

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export type Role = "admin" | "employee";

export interface AuthUser {
  email: string;
  name: string;
  role: Role;
}

async function fetchCurrentUser(): Promise<AuthUser | null> {
  const res = await fetch(`${API_BASE_URL}/auth/me`, {
    credentials: "include",
  });
  if (res.status === 401) return null; // expected "signed out" state, not an error
  if (!res.ok) throw new Error("Failed to check sign-in status");
  return res.json();
}

export function useAuth() {
  const queryClient = useQueryClient();

  const { data, isLoading } = useQuery({
    queryKey: ["auth-me"],
    queryFn: fetchCurrentUser,
    staleTime: 60_000,
    retry: false,
  });

  const isAuthenticated = !!data;
  const isAdmin = data?.role === "admin";

  const login = () => {
    window.location.href = `${API_BASE_URL}/auth/login`;
  };

  const logout = async () => {
    await fetch(`${API_BASE_URL}/auth/logout`, {
      method: "POST",
      credentials: "include",
    }).catch(() => {
      // Even if the network call fails, drop local auth state below so the
      // UI doesn't strand the user on a "logged in" screen with a dead session.
    });
    queryClient.setQueryData(["auth-me"], null);
    queryClient.clear(); // drop any cached chat/session data tied to this user
  };

  return { user: data ?? null, isAuthenticated, isAdmin, isLoading, login, logout };
}
