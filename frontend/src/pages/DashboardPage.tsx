import { Link } from "wouter";
import { CalendarDays, Clock, TrendingUp, Users, ArrowRight, Loader2, AlertCircle } from "lucide-react";
import { AppShell } from "@/components/AppShell";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { useAuth } from "@/hooks/use-auth";
import { useLeaveBalance } from "@/hooks/use-leave";

function LeaveBalanceCard({
  leaveType,
  balance,
  entitlement,
  accrual,
}: {
  leaveType: string;
  balance: number | null;
  entitlement: number | null;
  accrual: { next_accrual_date: string; days_until: number; accrual_amount: number } | null;
}) {
  const pct = entitlement && entitlement > 0 ? Math.min(100, ((balance ?? 0) / entitlement) * 100) : null;

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base flex items-center justify-between">
          {leaveType}
          <span className="text-2xl font-display font-bold text-primary">{balance ?? "—"}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="pt-0 space-y-3">
        {entitlement != null && (
          <>
            <Progress value={pct ?? 0} />
            <p className="text-xs text-muted-foreground">
              {balance ?? 0} of {entitlement} day(s)/year available
            </p>
          </>
        )}
        {accrual && (
          <div className="flex items-center gap-2 text-xs text-muted-foreground pt-1 border-t border-border/30">
            <TrendingUp className="w-3.5 h-3.5 text-primary/70 flex-shrink-0" />
            <span>
              +{accrual.accrual_amount} day(s) accrue{" "}
              {accrual.days_until === 0 ? "today" : `in ${accrual.days_until} day(s)`} ({accrual.next_accrual_date})
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function QuickLink({ href, icon: Icon, label, description }: { href: string; icon: typeof Clock; label: string; description: string }) {
  return (
    <Link
      href={href}
      className="flex items-center gap-3 p-4 rounded-2xl border border-border/40 bg-white/[0.02] hover:bg-white/[0.05] hover:border-primary/30 transition-all group"
    >
      <div className="w-10 h-10 rounded-xl bg-primary/10 border border-primary/20 flex items-center justify-center flex-shrink-0">
        <Icon className="w-4.5 h-4.5 text-primary" />
      </div>
      <div className="flex-1 min-w-0">
        <p className="text-sm font-semibold text-foreground">{label}</p>
        <p className="text-xs text-muted-foreground truncate">{description}</p>
      </div>
      <ArrowRight className="w-4 h-4 text-muted-foreground/40 group-hover:text-primary group-hover:translate-x-0.5 transition-all flex-shrink-0" />
    </Link>
  );
}

export default function DashboardPage() {
  const { user } = useAuth();
  const { data, isLoading, isError } = useLeaveBalance();

  return (
    <AppShell>
      <div className="max-w-5xl mx-auto px-6 py-8">
        <h1 className="text-2xl font-display font-bold text-foreground mb-1">
          Welcome back{user?.name ? `, ${user.name.split(" ")[0]}` : ""}
        </h1>
        <p className="text-sm text-muted-foreground mb-8">Here's where things stand today.</p>

        <section className="mb-10">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground/60 mb-3">
            Your Leave Balance
          </h2>

          {isLoading && (
            <div className="h-32 flex items-center justify-center text-muted-foreground gap-2">
              <Loader2 className="w-5 h-5 animate-spin" /> Loading your leave balance…
            </div>
          )}

          {isError && (
            <div className="flex items-center gap-2 p-4 rounded-xl bg-destructive/8 border border-destructive/20 text-sm text-destructive">
              <AlertCircle className="w-4 h-4 flex-shrink-0" />
              Couldn't load your leave balance right now.
            </div>
          )}

          {!isLoading && !isError && (!data?.balances || data.balances.length === 0) && (
            <p className="text-sm text-muted-foreground">No leave balance records found for your account yet.</p>
          )}

          {!isLoading && !isError && data && data.balances.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {data.balances.map((b) => (
                <LeaveBalanceCard
                  key={b.leave_type}
                  leaveType={b.leave_type}
                  balance={b.balance}
                  entitlement={b.entitlement}
                  accrual={b.accrual}
                />
              ))}
            </div>
          )}
        </section>

        <section>
          <h2 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground/60 mb-3">
            Quick Actions
          </h2>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <QuickLink href="/leave" icon={Clock} label="Apply for leave" description="Submit a new request or check status" />
            <QuickLink href="/calendar" icon={CalendarDays} label="Holiday & team calendar" description="See upcoming holidays and who's out" />
            <QuickLink href="/directory" icon={Users} label="Company directory" description="Find a colleague's contact details" />
            <QuickLink href="/attendance" icon={Clock} label="Attendance" description="View your history or request a fix" />
          </div>
        </section>
      </div>
    </AppShell>
  );
}
