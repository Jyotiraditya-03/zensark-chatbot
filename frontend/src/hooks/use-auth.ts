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

interface AuthConfig {
  internal_login_enabled: boolean;
}

async function fetchAuthConfig(): Promise<AuthConfig> {
  const res = await fetch(`${API_BASE_URL}/auth/config`, { credentials: "include" });
  if (!res.ok) return { internal_login_enabled: false };
  return res.json();
}

export interface CredentialResult {
  ok: boolean;
  error?: string;
}

export function useAuth() {
  const queryClient = useQueryClient();

  const { data, isLoading } = useQuery({
    queryKey: ["auth-me"],
    queryFn: fetchCurrentUser,
    staleTime: 60_000,
    retry: false,
  });

  const { data: config } = useQuery({
    queryKey: ["auth-config"],
    queryFn: fetchAuthConfig,
    staleTime: 5 * 60_000,
    retry: false,
  });

  const isAuthenticated = !!data;
  const isAdmin = data?.role === "admin";

  const login = () => {
    window.location.href = `${API_BASE_URL}/auth/login`;
  };

  // Shared by both internal login and claim - same request/response shape,
  // both end in a session cookie the backend just set.
  const submitCredentials = async (
    path: "login" | "claim",
    email: string,
    password: string,
  ): Promise<CredentialResult> => {
    try {
      const res = await fetch(`${API_BASE_URL}/auth/internal/${path}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        return { ok: false, error: body.detail || "Something went wrong. Please try again." };
      }
      await queryClient.invalidateQueries({ queryKey: ["auth-me"] });
      return { ok: true };
    } catch {
      return { ok: false, error: "Couldn't reach the server. Please check your connection and try again." };
    }
  };

  const loginInternal = (email: string, password: string) => submitCredentials("login", email, password);
  const claimInternal = (email: string, password: string) => submitCredentials("claim", email, password);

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

  return {
    user: data ?? null,
    isAuthenticated,
    isAdmin,
    isLoading,
    login,
    logout,
    internalLoginEnabled: config?.internal_login_enabled ?? false,
    loginInternal,
    claimInternal,
  };
}
