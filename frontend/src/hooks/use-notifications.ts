import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL } from "./use-api-config";

export type NotificationCategory =
  | "leave_status"
  | "holiday"
  | "birthday"
  | "anniversary"
  | "pending_approvals";

export interface Notification {
  id: string;
  category: NotificationCategory;
  message: string;
  severity: "info" | "success" | "warning";
}

export function useNotifications(enabled: boolean = true) {
  return useQuery({
    queryKey: ["notifications"],
    queryFn: async (): Promise<{ notifications: Notification[]; count: number }> => {
      const res = await fetch(`${API_BASE_URL}/hr/notifications`, { credentials: "include" });
      if (!res.ok) throw new Error("Failed to fetch notifications");
      return res.json();
    },
    enabled,
    // Computed-on-read (see backend/hr/notifications.py) - polling is what
    // makes "new" notifications actually show up without a page refresh.
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

export function useAckNotification() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (notificationId: string) => {
      const res = await fetch(`${API_BASE_URL}/hr/notifications/${encodeURIComponent(notificationId)}/ack`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) throw new Error("Failed to acknowledge notification");
      return res.json();
    },
    onMutate: async (notificationId: string) => {
      await queryClient.cancelQueries({ queryKey: ["notifications"] });
      const previous = queryClient.getQueryData<{ notifications: Notification[]; count: number }>(["notifications"]);
      if (previous) {
        queryClient.setQueryData(["notifications"], {
          notifications: previous.notifications.filter((n) => n.id !== notificationId),
          count: Math.max(0, previous.count - 1),
        });
      }
      return { previous };
    },
    onError: (_err, _notificationId, context) => {
      if (context?.previous) queryClient.setQueryData(["notifications"], context.previous);
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: ["notifications"] });
    },
  });
}
