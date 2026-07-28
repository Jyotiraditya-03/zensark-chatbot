import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";
import type { LeaveAccrualProjection } from "./use-leave";

export interface LeavePolicy {
  leave_type: string;
  annual_entitlement: number;
  accrual_frequency: "monthly" | "quarterly" | "yearly";
  accrual_anchor_day: number;
  projection: LeaveAccrualProjection;
}

export function useLeavePolicies(enabled: boolean = true) {
  return useQuery({
    queryKey: ["leave-policy"],
    queryFn: async (): Promise<{ policies: LeavePolicy[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-policy`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch the leave policy");
      return res.json();
    },
    enabled,
  });
}

export interface UpsertLeavePolicyInput {
  leave_type: string;
  annual_entitlement: number;
  accrual_frequency: "monthly" | "quarterly" | "yearly";
  accrual_anchor_day: number;
}

export function useUpsertLeavePolicy() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: UpsertLeavePolicyInput) => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-policy`, {
        method: "PUT",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify(input),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || "Failed to save the leave policy");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["leave-policy"] });
    },
  });
}

export function useDeleteLeavePolicy() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (leaveType: string) => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-policy/${encodeURIComponent(leaveType)}`, {
        method: "DELETE",
        credentials: "include",
      });
      if (!res.ok) throw new Error("Failed to delete the leave policy entry");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["leave-policy"] });
    },
  });
}
