import { useQuery } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export interface AuditEntry {
  id: number;
  actor_email: string;
  action: string;
  target: string | null;
  detail: Record<string, unknown>;
  created_at: string;
}

export function useAuditLog(enabled: boolean = true) {
  return useQuery({
    queryKey: ["audit-log"],
    queryFn: async (): Promise<{ entries: AuditEntry[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/audit-log`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch the audit log");
      return res.json();
    },
    enabled,
  });
}
