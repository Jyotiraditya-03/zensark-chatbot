import { useState, type ReactNode, type ComponentType } from "react";
import { Link, useLocation } from "wouter";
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
  Plug,
  Menu,
  X,
  LogOut,
  Loader2,
} from "lucide-react";
import { cn } from "@/lib/utils";
import { useAuth } from "@/hooks/use-auth";
import { SignInGate } from "@/pages/ChatPage";
import { NotificationBell } from "@/components/NotificationBell";

interface NavItem {
  href: string;
  label: string;
  icon: ComponentType<{ className?: string }>;
  adminOnly?: boolean;
  // Admin OR a direct manager with reports of their own - broader than
  // adminOnly, used only by Approvals (see useAuth's isApprover).
  approverOnly?: boolean;
}

const NAV_ITEMS: NavItem[] = [
  { href: "/", label: "Chat", icon: MessageSquare },
  { href: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { href: "/leave", label: "Leave", icon: Clock },
  { href: "/calendar", label: "Calendar", icon: CalendarDays },
  { href: "/directory", label: "Directory", icon: Users },
  { href: "/attendance", label: "Attendance", icon: Clock },
  { href: "/profile", label: "Profile", icon: UserCircle },
  { href: "/admin/approvals", label: "Approvals", icon: ClipboardCheck, approverOnly: true },
  { href: "/admin/analytics", label: "Analytics", icon: BarChart3, adminOnly: true },
  { href: "/admin/policy", label: "Policy Settings", icon: Settings, adminOnly: true },
  { href: "/admin/audit-log", label: "Audit Log", icon: ScrollText, adminOnly: true },
  { href: "/admin/zoho-health", label: "Zoho Health", icon: Plug, adminOnly: true },
];

// Persistent nav rail for every HR-portal page (Dashboard, Leave, Calendar,
// Directory, Attendance, admin pages). Deliberately does NOT touch
// ChatPage.tsx's existing Sidebar/UserSidebar - those already work well and
// carry chat-specific state (session list, document upload); duplicating
// their content into this shell would be a much bigger, riskier refactor
// than what a new dashboard actually needs. Chat itself stays exactly as it
// was, just gains an entry in this rail so it's reachable from every other
// page too.
export function AppShell({ children }: { children: ReactNode }) {
  const { user, isAuthenticated, isAdmin, isApprover, isLoading, login, logout } = useAuth();
  const [location] = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);

  if (isLoading) {
    return (
      <div className="flex h-screen w-full items-center justify-center bg-background">
        <Loader2 className="w-7 h-7 animate-spin text-primary" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <SignInGate onSignIn={login} />;
  }

  const items = NAV_ITEMS.filter((item) => {
    if (item.approverOnly) return isApprover;
    if (item.adminOnly) return isAdmin;
    return true;
  });

  const nav = (
    <nav className="flex-1 overflow-y-auto px-2 py-2 space-y-0.5 custom-scrollbar">
      {items.map((item) => {
        const Icon = item.icon;
        const active = location === item.href;
        return (
          <Link
            key={item.href}
            href={item.href}
            onClick={() => setMobileOpen(false)}
            className={cn(
              "flex items-center gap-2.5 px-3 py-2.5 rounded-xl text-[13px] font-medium transition-all duration-150",
              active
                ? "bg-white/8 text-foreground"
                : "text-muted-foreground hover:text-foreground hover:bg-white/5",
            )}
          >
            <Icon className="w-4 h-4 flex-shrink-0 opacity-70" />
            {item.label}
          </Link>
        );
      })}
    </nav>
  );

  const body = (
    <div className="h-full flex flex-col">
      <div className="px-3 pt-5 pb-3">
        <div className="relative flex items-center justify-center mb-4">
          <img src="/images/zensark-logo.png" alt="Zensark" className="relative w-[150px] object-contain" />
          <button
            className="md:hidden absolute right-1 top-1/2 -translate-y-1/2 w-8 h-8 rounded-lg flex items-center justify-center text-muted-foreground hover:text-foreground hover:bg-white/5 transition-all"
            onClick={() => setMobileOpen(false)}
          >
            <X className="w-4 h-4" />
          </button>
        </div>
        <div
          className="h-px w-full rounded-full"
          style={{
            background:
              "linear-gradient(90deg, transparent, rgba(75,142,240,0.4), rgba(155,121,224,0.4), transparent)",
          }}
        />
      </div>

      {nav}

      <div className="px-4 pb-2">
        <p className="text-[10px] text-muted-foreground/40">
          Press <kbd className="px-1 py-0.5 rounded bg-white/5 border border-white/10 font-mono">Ctrl</kbd>+
          <kbd className="px-1 py-0.5 rounded bg-white/5 border border-white/10 font-mono">K</kbd> to search
        </p>
      </div>

      <div className="px-3 py-3 border-t border-white/5 space-y-1.5">
        <div className="flex items-center justify-between px-1">
          <p className="text-[11px] text-muted-foreground/60 truncate" title={user?.email}>
            {user?.email}
          </p>
          <NotificationBell />
        </div>
        <button
          onClick={() => logout()}
          className="w-full flex items-center gap-2 px-3 py-2 rounded-lg text-[12px] text-muted-foreground hover:text-destructive hover:bg-destructive/8 transition-all"
        >
          <LogOut className="w-3.5 h-3.5" />
          Sign out
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex h-screen w-full bg-background overflow-hidden">
      {/* Desktop rail */}
      <aside
        className="hidden md:flex flex-col w-[230px] h-full border-r z-40 flex-shrink-0"
        style={{
          background: "rgba(11,17,32,0.75)",
          backdropFilter: "blur(24px) saturate(1.6)",
          WebkitBackdropFilter: "blur(24px) saturate(1.6)",
          borderColor: "rgba(255,255,255,0.07)",
        }}
      >
        {body}
      </aside>

      {/* Mobile hamburger */}
      <button
        className="md:hidden fixed top-4 left-4 z-50 w-9 h-9 rounded-lg flex items-center justify-center"
        style={{
          background: "rgba(255,255,255,0.07)",
          border: "1px solid rgba(255,255,255,0.1)",
          backdropFilter: "blur(12px)",
        }}
        onClick={() => setMobileOpen((v) => !v)}
        aria-label="Toggle navigation"
      >
        {mobileOpen ? <X className="w-4 h-4" /> : <Menu className="w-4 h-4" />}
      </button>

      {/* Mobile overlay + rail */}
      {mobileOpen && (
        <>
          <div
            className="md:hidden fixed inset-0 z-[60]"
            style={{ background: "rgba(5,9,18,0.7)", backdropFilter: "blur(4px)" }}
            onClick={() => setMobileOpen(false)}
          />
          <aside
            className="fixed inset-y-0 left-0 w-[260px] z-[70] md:hidden border-r"
            style={{
              background: "rgba(11,17,32,0.95)",
              backdropFilter: "blur(24px) saturate(1.6)",
              WebkitBackdropFilter: "blur(24px) saturate(1.6)",
              borderColor: "rgba(255,255,255,0.07)",
            }}
          >
            {body}
          </aside>
        </>
      )}

      <main className="relative flex-1 h-full overflow-y-auto">{children}</main>
    </div>
  );
}
