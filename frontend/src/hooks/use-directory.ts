import { useQuery } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export interface DirectoryEntry {
  name: string;
  email: string;
  department: string | null;
  designation: string | null;
  location: string | null;
}

export function useDirectory(enabled: boolean = true) {
  return useQuery({
    queryKey: ["directory"],
    queryFn: async (): Promise<{ directory: DirectoryEntry[]; count: number }> => {
      const res = await fetch(`${API_BASE_URL}/hr/directory`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch the employee directory");
      return res.json();
    },
    staleTime: 60_000,
    enabled,
  });
}
