import { useQuery } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export interface Holiday {
  name?: string;
  Holidayname?: string;
  HolidayName?: string;
  date?: string;
  Holidaydate?: string;
  HolidayDate?: string;
  [key: string]: unknown;
}

// Zoho's exact holiday field names are unconfirmed for this org (see
// mcp_server/zoho_people_client.py's get_holidays docstring) - this reads
// whichever of the name/date variants is actually present rather than
// assuming one.
export function holidayName(h: Holiday): string {
  return h.name || h.Holidayname || h.HolidayName || "Holiday";
}

export function holidayDate(h: Holiday): string | undefined {
  return h.date || h.Holidaydate || h.HolidayDate;
}

export function useHolidays(enabled: boolean = true) {
  return useQuery({
    queryKey: ["holidays"],
    queryFn: async (): Promise<{ holidays: Holiday[] }> => {
      const res = await fetch(`${API_BASE_URL}/hr/holidays`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch holidays");
      return res.json();
    },
    staleTime: 5 * 60_000,
    enabled,
  });
}
