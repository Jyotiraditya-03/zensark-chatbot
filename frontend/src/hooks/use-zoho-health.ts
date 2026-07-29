import { useQuery } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export interface ZohoLastError {
  message: string;
  at: string;
}

export interface ZohoConnectionHealth {
  admin_connection_configured: boolean;
  admin_connection_alive: boolean;
  admin_connection_error: string | null;
  configured_scopes: string[];
  configured_scopes_note: string;
  last_zoho_api_error: ZohoLastError | null;
}

export function useZohoConnectionHealth(enabled: boolean = true) {
  return useQuery({
    queryKey: ["zoho-connection-health"],
    queryFn: async (): Promise<ZohoConnectionHealth> => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/zoho-connection-health`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch Zoho connection health");
      return res.json();
    },
    enabled,
    // Not push-driven and admin visits this rarely - a light poll keeps it
    // reasonably fresh without needing a manual refresh button, but 60s
    // instead of react-query's default staleness is enough for what's a
    // slow-changing signal (a token doesn't lose its scopes mid-session).
    refetchInterval: 60_000,
  });
}
