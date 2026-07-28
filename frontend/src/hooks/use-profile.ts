import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";

export interface EmployeeProfile {
  employee_id: string | null;
  first_name: string | null;
  last_name: string | null;
  email: string | null;
  department: string | null;
  designation: string | null;
  employment_status: string | null;
  date_of_joining: string | null;
  location: string | null;
}

export function useProfile(enabled: boolean = true) {
  return useQuery({
    queryKey: ["profile"],
    queryFn: async (): Promise<EmployeeProfile> => {
      const res = await fetch(`${API_BASE_URL}/hr/profile`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch your profile");
      return res.json();
    },
    enabled,
  });
}

export interface UpdateProfileInput {
  mobile?: string;
  emergency_contact_name?: string;
  emergency_contact_number?: string;
}

export function useUpdateProfile() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (input: UpdateProfileInput) => {
      const res = await fetch(`${API_BASE_URL}/hr/profile`, {
        method: "PUT",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify(input),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || "Failed to update your profile");
      }
      return res.json();
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["profile"] });
    },
  });
}
