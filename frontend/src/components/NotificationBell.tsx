import { Bell, Calendar, Cake, PartyPopper, ClipboardCheck, Info, X } from "lucide-react";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useAckNotification, useNotifications, type Notification, type NotificationCategory } from "@/hooks/use-notifications";
import { cn } from "@/lib/utils";

const CATEGORY_ICON: Record<NotificationCategory, React.ComponentType<{ className?: string }>> = {
  leave_status: ClipboardCheck,
  holiday: Calendar,
  birthday: Cake,
  anniversary: PartyPopper,
  pending_approvals: Info,
};

function NotificationRow({ notification, onAck }: { notification: Notification; onAck: (id: string) => void }) {
  const Icon = CATEGORY_ICON[notification.category] ?? Info;
  const severityColor =
    notification.severity === "success"
      ? "text-emerald-400"
      : notification.severity === "warning"
        ? "text-amber-400"
        : "text-primary";

  return (
    <div className="group flex items-start gap-2.5 px-2 py-2.5 rounded-xl hover:bg-white/5 transition-colors">
      <Icon className={cn("w-4 h-4 mt-0.5 flex-shrink-0", severityColor)} />
      <p className="text-[12.5px] leading-relaxed text-foreground/90 flex-1">{notification.message}</p>
      <button
        onClick={() => onAck(notification.id)}
        className="opacity-0 group-hover:opacity-100 text-muted-foreground/50 hover:text-foreground transition-opacity flex-shrink-0"
        aria-label="Dismiss"
      >
        <X className="w-3.5 h-3.5" />
      </button>
    </div>
  );
}

export function NotificationBell() {
  const { data, isLoading } = useNotifications();
  const ackMutation = useAckNotification();

  const notifications = data?.notifications ?? [];
  const count = notifications.length;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          className="relative w-8 h-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-white/5 transition-all"
          aria-label="Notifications"
        >
          <Bell className="w-4 h-4" />
          {count > 0 && (
            <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-primary text-[9px] font-bold text-primary-foreground flex items-center justify-center">
              {count > 9 ? "9+" : count}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-80 p-2 max-h-[70vh] overflow-y-auto">
        <p className="text-[11px] font-semibold uppercase tracking-wide text-muted-foreground/60 px-2 py-1.5">
          Notifications
        </p>
        {isLoading && <p className="text-[12px] text-muted-foreground px-2 py-3">Loading…</p>}
        {!isLoading && notifications.length === 0 && (
          <p className="text-[12px] text-muted-foreground px-2 py-3">You're all caught up.</p>
        )}
        <div className="space-y-0.5">
          {notifications.map((n) => (
            <NotificationRow key={n.id} notification={n} onAck={(id) => ackMutation.mutate(id)} />
          ))}
        </div>
      </PopoverContent>
    </Popover>
  );
}
