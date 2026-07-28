import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";

export interface AttendanceRecord {
  record_id: string | null;
  date: string | null;
  check_in: string | null;
  check_out: string | null;
  status: string | null;
}

export function useAttendance(enabled: boolean = true) {
  return useQuery({
    queryKey: ["attendance"],
    queryFn: async (): Promise<{ attendance: AttendanceRecord[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/attendance`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch attendance");
      return res.json();
    },
    enabled,
  });
}

export interface RegularizeAttendanceInput {
  date: string; // yyyy-mm-dd
  check_in: string;
  check_out: string;
  reason?: string;
}

export function useRegularizeAttendance() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: RegularizeAttendanceInput) => {
      const res = await fetch(`${API_BASE_URL}/hr/attendance/regularize`, {
        method: "POST",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify({ reason: "", ...input }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || "Failed to submit regularization request");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
  });
}
