import { useEffect, useState } from "react";
import { useLocation } from "wouter";
import {
  LayoutDashboard,
  CalendarDays,
  Users,
  Clock,
  MessageSquare,
  ClipboardCheck,
  BarChart3,
  Settings,
  UserCircle,
  ScrollText,
  Plus,
} from "lucide-react";
import { CommandDialog, CommandEmpty, CommandGroup, CommandInput, CommandItem, CommandList } from "@/components/ui/command";
import { useAuth } from "@/hooks/use-auth";

// Mounted once in App.tsx, outside the route switch, so Ctrl/Cmd+K works
// from every page - including ChatPage, which doesn't render AppShell.
export function CommandPalette() {
  const [open, setOpen] = useState(false);
  const [, setLocation] = useLocation();
  const { isAuthenticated, isAdmin } = useAuth();

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setOpen((v) => !v);
      }
    };
    document.addEventListener("keydown", handler);
    return () => document.removeEventListener("keydown", handler);
  }, []);

  if (!isAuthenticated) return null;

  const go = (path: string) => {
    setLocation(path);
    setOpen(false);
  };

  return (
    <CommandDialog open={open} onOpenChange={setOpen}>
      <CommandInput placeholder="Jump to a page or action…" />
      <CommandList>
        <CommandEmpty>No results found.</CommandEmpty>
        <CommandGroup heading="Navigate">
          <CommandItem onSelect={() => go("/")}>
            <MessageSquare className="mr-2 h-4 w-4" />
            Chat
          </CommandItem>
          <CommandItem onSelect={() => go("/dashboard")}>
            <LayoutDashboard className="mr-2 h-4 w-4" />
            Dashboard
          </CommandItem>
          <CommandItem onSelect={() => go("/leave")}>
            <Clock className="mr-2 h-4 w-4" />
            Leave
          </CommandItem>
          <CommandItem onSelect={() => go("/calendar")}>
            <CalendarDays className="mr-2 h-4 w-4" />
            Calendar
          </CommandItem>
          <CommandItem onSelect={() => go("/directory")}>
            <Users className="mr-2 h-4 w-4" />
            Directory
          </CommandItem>
          <CommandItem onSelect={() => go("/attendance")}>
            <Clock className="mr-2 h-4 w-4" />
            Attendance
          </CommandItem>
          <CommandItem onSelect={() => go("/profile")}>
            <UserCircle className="mr-2 h-4 w-4" />
            Profile
          </CommandItem>
        </CommandGroup>

        {isAdmin && (
          <CommandGroup heading="Admin">
            <CommandItem onSelect={() => go("/admin/approvals")}>
              <ClipboardCheck className="mr-2 h-4 w-4" />
              Approvals
            </CommandItem>
            <CommandItem onSelect={() => go("/admin/analytics")}>
              <BarChart3 className="mr-2 h-4 w-4" />
              Analytics
            </CommandItem>
            <CommandItem onSelect={() => go("/admin/policy")}>
              <Settings className="mr-2 h-4 w-4" />
              Policy Settings
            </CommandItem>
            <CommandItem onSelect={() => go("/admin/audit-log")}>
              <ScrollText className="mr-2 h-4 w-4" />
              Audit Log
            </CommandItem>
          </CommandGroup>
        )}

        <CommandGroup heading="Quick Actions">
          <CommandItem onSelect={() => go("/leave")}>
            <Plus className="mr-2 h-4 w-4" />
            Apply for leave
          </CommandItem>
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
