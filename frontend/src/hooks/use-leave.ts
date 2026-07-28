import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";

export interface LeaveAccrualProjection {
  next_accrual_date: string;
  days_until: number;
  accrual_amount: number;
}

export interface LeaveBalance {
  leave_type: string;
  balance: number | null;
  booked: number | null;
  entitlement: number | null;
  accrual: LeaveAccrualProjection | null;
}

export interface LeaveRequest {
  record_id: string | null;
  leave_type: string | null;
  from_date: string | null;
  to_date: string | null;
  days: string | number | null;
  status: string | null;
  reason: string | null;
  employee_erecno?: string | null;
  employee_name?: string | null;
}

async function throwOnError(res: Response, fallback: string) {
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body.detail || fallback);
  }
}

export function useLeaveBalance(enabled: boolean = true) {
  return useQuery({
    queryKey: ["leave-balance"],
    queryFn: async (): Promise<{ balances: LeaveBalance[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/leave/balance`, { credentials: "include" });
      await throwOnError(res, "Failed to fetch leave balance");
      return res.json();
    },
    enabled,
  });
}

export function useLeaveRequests(enabled: boolean = true) {
  return useQuery({
    queryKey: ["leave-requests"],
    queryFn: async (): Promise<{ requests: LeaveRequest[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/leave/requests`, { credentials: "include" });
      await throwOnError(res, "Failed to fetch leave requests");
      return res.json();
    },
    enabled,
  });
}

export interface ApplyLeaveInput {
  leave_type: string;
  from_date: string; // yyyy-mm-dd
  to_date: string; // yyyy-mm-dd
  day_type?: "full" | "half";
  reason?: string;
}

export function useApplyLeave() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: ApplyLeaveInput) => {
      const res = await fetch(`${API_BASE_URL}/hr/leave/apply`, {
        method: "POST",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify({ day_type: "full", reason: "", ...input }),
      });
      await throwOnError(res, "Failed to submit leave application");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["leave-requests"] });
      queryClient.invalidateQueries({ queryKey: ["leave-balance"] });
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}

export function useCancelLeave() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (recordId: string) => {
      const res = await fetch(`${API_BASE_URL}/hr/leave/${encodeURIComponent(recordId)}/cancel`, {
        method: "POST",
        credentials: "include",
      });
      await throwOnError(res, "Failed to cancel leave request");
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["leave-requests"] });
      queryClient.invalidateQueries({ queryKey: ["leave-balance"] });
    },
  });
}
