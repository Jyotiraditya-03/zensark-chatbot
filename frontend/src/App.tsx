import { Switch, Route, Router as WouterRouter, Redirect } from "wouter";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Loader2 } from "lucide-react";
import { Toaster } from "@/components/ui/toaster";
import { TooltipProvider } from "@/components/ui/tooltip";
import { CommandPalette } from "@/components/CommandPalette";
import ChatPage from "@/pages/ChatPage";
import DashboardPage from "@/pages/DashboardPage";
import LeavePage from "@/pages/LeavePage";
import CalendarPage from "@/pages/CalendarPage";
import DirectoryPage from "@/pages/DirectoryPage";
import AttendancePage from "@/pages/AttendancePage";
import ProfilePage from "@/pages/ProfilePage";
import ApprovalsPage from "@/pages/ApprovalsPage";
import AnalyticsPage from "@/pages/AnalyticsPage";
import PolicySettingsPage from "@/pages/PolicySettingsPage";
import AuditLogPage from "@/pages/AuditLogPage";
import ZohoHealthPage from "@/pages/ZohoHealthPage";
import NotFound from "@/pages/not-found";
import { useAuth } from "@/hooks/use-auth";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
    },
  },
});

// Route-level role gate: AppShell already handles "not signed in" (every
// page renders it), but doesn't restrict a signed-in employee from an
// admin-only route - that's this component's one job. isLoading is checked
// separately from isAdmin so a legitimate admin isn't redirected away
// during the brief window before /auth/me resolves.
function RequireAdmin({ component: Component }: { component: React.ComponentType }) {
  const { isAdmin, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="flex h-screen w-full items-center justify-center bg-background">
        <Loader2 className="w-7 h-7 animate-spin text-primary" />
      </div>
    );
  }

  if (!isAdmin) return <Redirect to="/dashboard" />;
  return <Component />;
}

// Same shape as RequireAdmin, but for the broader "may approve leave"
// gate (global admin OR a direct reporting manager - see useAuth's
// isApprover) - used only by the Approvals route, since that's the one
// dashboard page a non-admin manager is now allowed onto.
function RequireApprover({ component: Component }: { component: React.ComponentType }) {
  const { isApprover, isLoading } = useAuth();

  if (isLoading) {
    return (
      <div className="flex h-screen w-full items-center justify-center bg-background">
        <Loader2 className="w-7 h-7 animate-spin text-primary" />
      </div>
    );
  }

  if (!isApprover) return <Redirect to="/dashboard" />;
  return <Component />;
}

function Router() {
  return (
    <Switch>
      <Route path="/" component={ChatPage} />
      <Route path="/dashboard" component={DashboardPage} />
      <Route path="/leave" component={LeavePage} />
      <Route path="/calendar" component={CalendarPage} />
      <Route path="/directory" component={DirectoryPage} />
      <Route path="/attendance" component={AttendancePage} />
      <Route path="/profile" component={ProfilePage} />
      <Route path="/admin/approvals">
        <RequireApprover component={ApprovalsPage} />
      </Route>
      <Route path="/admin/analytics">
        <RequireAdmin component={AnalyticsPage} />
      </Route>
      <Route path="/admin/policy">
        <RequireAdmin component={PolicySettingsPage} />
      </Route>
      <Route path="/admin/audit-log">
        <RequireAdmin component={AuditLogPage} />
      </Route>
      <Route path="/admin/zoho-health">
        <RequireAdmin component={ZohoHealthPage} />
      </Route>
      <Route component={NotFound} />
    </Switch>
  );
}

function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider>
        <WouterRouter base={import.meta.env.BASE_URL.replace(/\/$/, "")}>
          <Router />
          <CommandPalette />
        </WouterRouter>
        <Toaster />
      </TooltipProvider>
    </QueryClientProvider>
  );
}

export default App;
