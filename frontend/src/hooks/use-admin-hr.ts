import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";
import type { LeaveRequest } from "./use-leave";

async function throwOnError(res: Response, fallback: string) {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || fallback);
  }
}

export function usePendingLeaveRequests(enabled: boolean = true) {
  return useQuery({
    queryKey: ["admin-leave-requests", "pending"],
    queryFn: async (): Promise<{ requests: LeaveRequest[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-requests?status=pending`, { credentials: "include" });
      await throwOnError(res, "Failed to fetch pending leave requests");
      return res.json();
    },
    enabled,
  });
}

export function useApproveLeave() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (recordId: string) => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-requests/${encodeURIComponent(recordId)}/approve`, {
        method: "POST",
        credentials: "include",
      });
      await throwOnError(res, "Failed to approve leave request");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin-leave-requests"] });
      queryClient.invalidateQueries({ queryKey: ["admin-leave-calendar"] });
    },
  });
}

export function useRejectLeave() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ recordId, comment }: { recordId: string; comment?: string }) => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-requests/${encodeURIComponent(recordId)}/reject`, {
        method: "POST",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify({ comment: comment ?? "" }),
      });
      await throwOnError(res, "Failed to reject leave request");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["admin-leave-requests"] });
    },
  });
}

export interface WhoIsOut extends LeaveRequest {
  employee_name: string | null;
}

export function useAdminLeaveCalendar(from?: string, to?: string, enabled: boolean = true) {
  return useQuery({
    queryKey: ["admin-leave-calendar", from, to],
    queryFn: async (): Promise<{ who_is_out: WhoIsOut[] }> => {
      const params = new URLSearchParams();
      if (from) params.set("from", from);
      if (to) params.set("to", to);
      const qs = params.toString();
      const res = await fetch(`${API_BASE_URL}/hr/admin/leave-calendar${qs ? `?${qs}` : ""}`, {
        credentials: "include",
      });
      await throwOnError(res, "Failed to fetch the leave calendar");
      return res.json();
    },
    enabled,
  });
}

export interface HrAnalyticsSummary {
  headcount_total: number;
  headcount_by_department: Record<string, number>;
  leave_by_erecno: Record<string, { leave_type: string; balance: number | null; booked: number | null }[]>;
}

export function useAdminAnalytics(enabled: boolean = true) {
  return useQuery({
    queryKey: ["admin-analytics"],
    queryFn: async (): Promise<HrAnalyticsSummary> => {
      const res = await fetch(`${API_BASE_URL}/hr/admin/analytics`, { credentials: "include" });
      await throwOnError(res, "Failed to fetch HR analytics");
      return res.json();
    },
    enabled,
  });
}
